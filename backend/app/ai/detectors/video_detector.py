import time
import hashlib
from pathlib import Path
from typing import List
import numpy as np
from PIL import Image
import cv2

from app.core.config import settings
from app.ai.detectors.base_detector import BaseDetector, DetectionOutput, IndicatorResult, FrameAnomaly
from app.ai.preprocessing.video_preprocessor import VideoPreprocessor
from app.ai.features.video_features import VideoFeatureExtractor
from app.ai.explainability.video_explainability import VideoExplainability
from app.ai.detectors.real_ai_detector import predict_ai_probability

class VideoDeepfakeDetector(BaseDetector):
    def __init__(self):
        super().__init__(
            model_name="DeepGuard Temporal Video Forensic Engine",
            model_version="v2.0.4-spatiotemporal",
            mode="prototype" if settings.DEMO_MODE else "production"
        )

    def detect(self, file_path: Path, original_filename: str) -> DetectionOutput:
        start_time = time.time()
        
        # 1. Sample Frames & Metadata
        frames, timestamps, metadata = VideoPreprocessor.extract_frames(file_path, max_frames=12)
        # Analyze video frames with the AI image detector
               
        frame_ai_scores = []

        for frame in frames:
            try:
                if isinstance(frame, Image.Image):
                    frame_image = frame.convert("RGB")
                else:
                    frame_array = np.asarray(frame).astype(np.uint8)
                    frame_image = Image.fromarray(frame_array).convert("RGB")

                score = predict_ai_probability(frame_image)

                if score is not None:
                    frame_ai_scores.append(score)

            except Exception as exc:
                print(f"Frame AI detection error: {exc}")

        if not frame_ai_scores:
            raise RuntimeError(
                "Video frame AI inference failed for all sampled frames."
            )

        frame_ai_probability = float(np.median(frame_ai_scores))
        peak_ai_probability = float(max(frame_ai_scores))

        # 2. Extract Temporal Features (grayscale MSE inter-frame delta statistics)
        temporal_metrics = VideoFeatureExtractor.analyze_temporal_consistency(frames, timestamps)

        # 3. Streaming file integrity hash
        sha256 = hashlib.sha256()
        with open(file_path, "rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                sha256.update(chunk)
        file_hash = sha256.hexdigest()

        jitter_factor = min(
            1.0,
            max(
                0.0,
                temporal_metrics["temporal_jitter_variance"] / 200.0
            )
        )

        delta_factor = min(
            1.0,
            max(
                0.0,
                temporal_metrics["avg_temporal_delta"] / 100.0
            )
        )

        temporal_score = (
            0.60 * (jitter_factor * 100.0) +
            0.40 * (delta_factor * 100.0)
        )

        # Final video score: 75% median frame ONNX probability + 25% pixel-delta temporal score
        composite_score = (
            0.75 * frame_ai_probability +
            0.25 * temporal_score
        )

        composite_score = max(
            1.0,
            min(99.0, composite_score)
        )

        indicators: List[IndicatorResult] = []

        if composite_score > 50.0:
            result = "LIKELY_DEEPFAKE"
            risk_level = "HIGH" if composite_score >= 70.0 else "MEDIUM"
            confidence = round(composite_score, 1)
            authenticity_score = round(100.0 - confidence, 1)
            explanation_summary = (
                f"AI-Generated: YES — AI score ({confidence:.1f}%) is higher than Real score ({authenticity_score:.1f}%) "
                f"across {len(frame_ai_scores)} sampled keyframes (median AI probability {frame_ai_probability:.1f}%, peak {peak_ai_probability:.1f}%)."
            )

            indicators.append(IndicatorResult(
                name="Per-Frame ONNX AI Score",
                category="ai_detection",
                severity="HIGH" if composite_score >= 70.0 else "MEDIUM",
                confidence=round(frame_ai_probability, 1),
                description="Median AI-generation probability across sampled video keyframes.",
                metric_value=f"Median: {frame_ai_probability:.1f}% | Peak: {peak_ai_probability:.1f}%"
            ))
            indicators.append(IndicatorResult(
                name="Inter-Frame Pixel Delta Variance",
                category="temporal",
                severity="HIGH" if composite_score >= 75.0 else "MEDIUM",
                confidence=round(temporal_score, 1),
                description="Grayscale MSE variance across consecutive sampled keyframes (may reflect scene cuts, motion, or flickering).",
                metric_value=f"MSE Var: {temporal_metrics['temporal_jitter_variance']}"
            ))
            indicators.append(IndicatorResult(
                name="Average Inter-Frame Pixel Delta",
                category="motion",
                severity="MEDIUM",
                confidence=round(temporal_score, 1),
                description="Mean frame-to-frame grayscale MSE across sampled frames.",
                metric_value=f"Avg MSE: {temporal_metrics['avg_temporal_delta']} (Peak at {temporal_metrics['max_delta_timestamp']}s)"
            ))
        elif composite_score == 50.0:
            result = "SUSPICIOUS"
            risk_level = "MEDIUM"
            confidence = 50.0
            authenticity_score = 50.0
            explanation_summary = (
                "Exact 50/50 tie between AI score (50.0%) and Real score (50.0%). Manual review is recommended."
            )
            indicators.append(IndicatorResult(
                name="Moderate Per-Frame & Delta Signals",
                category="compression",
                severity="MEDIUM",
                confidence=50.0,
                description="Equal AI and real composite scores across sampled frames.",
                metric_value=f"Median AI: {frame_ai_probability:.1f}% | Avg MSE: {temporal_metrics['avg_temporal_delta']}"
            ))
        else:
            result = "AUTHENTIC"
            risk_level = "LOW"
            authenticity_score = round(100.0 - composite_score, 1)
            confidence = authenticity_score
            explanation_summary = (
                f"AI-Generated: NO — Real score ({authenticity_score:.1f}%) is higher than AI score ({round(composite_score, 1):.1f}%) "
                f"across {len(frame_ai_scores)} sampled keyframes (median AI probability {frame_ai_probability:.1f}%)."
            )
            indicators.append(IndicatorResult(
                name="Low Per-Frame AI Probability",
                category="ai_detection",
                severity="LOW",
                confidence=round(100.0 - frame_ai_probability, 1),
                description="Sampled keyframes scored predominantly in the authentic/real class.",
                metric_value=f"Median AI: {frame_ai_probability:.1f}%"
            ))
            indicators.append(IndicatorResult(
                name="Consistent Inter-Frame Pixel Deltas",
                category="temporal",
                severity="LOW",
                confidence=round(max(0.0, 100.0 - temporal_score), 1),
                description="Low grayscale MSE variance across sampled keyframes.",
                metric_value=f"MSE Var: {temporal_metrics['temporal_jitter_variance']}"
            ))
            
        # 4. Generate Frame Anomaly Timeline
        frame_anomalies = VideoExplainability.generate_timeline_anomalies(
            temporal_metrics["frame_deltas"], confidence
        )

        processing_time = round(time.time() - start_time, 2)
        
        all_metadata = {
            **metadata,
            **temporal_metrics,
            "frames_analyzed": len(frames),
            "ai_frame_probability": round(frame_ai_probability, 2),
            "peak_ai_frame_probability": round(peak_ai_probability, 2),
            "temporal_score": round(temporal_score, 2),
            "final_ai_probability": round(composite_score, 2),
            "file_sha256": file_hash,
            "original_filename": original_filename
        }

        return DetectionOutput(
            result=result,
            confidence=confidence,
            authenticity_score=authenticity_score,
            risk_level=risk_level,
            model_name=self.model_name,
            model_version=self.model_version,
            model_mode=self.mode,
            processing_time=processing_time,
            explanation_summary=explanation_summary,
            indicators=indicators,
            frames=frame_anomalies,
            metadata=all_metadata,
            heatmap_path=None
        )
