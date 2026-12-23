import time
import hashlib
from pathlib import Path
from typing import List

from app.core.config import settings
from app.ai.detectors.base_detector import BaseDetector, DetectionOutput, IndicatorResult, FrameAnomaly
from app.ai.preprocessing.audio_preprocessor import AudioPreprocessor
from app.ai.features.audio_features import AudioFeatureExtractor
from app.ai.explainability.audio_explainability import AudioExplainability

class AudioDeepfakeDetector(BaseDetector):
    def __init__(self):
        super().__init__(
            model_name="DeepGuard Acoustic Spectral Analyzer",
            model_version="v2.0.0-spectral-heuristic",
            mode="heuristic"
        )

    def detect(self, file_path: Path, original_filename: str) -> DetectionOutput:
        start_time = time.time()

        # 1. Preprocess & Load Signal
        signal, sample_rate, metadata = AudioPreprocessor.load_audio_signal(file_path)

        # File integrity hash (for evidence chain only — never used for scoring)
        sha256 = hashlib.sha256()
        with open(file_path, "rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                sha256.update(chunk)
        file_hash = sha256.hexdigest()

        # If audio could not be decoded (e.g., compressed format without ffmpeg), report honestly
        if not metadata.get("audio_decoded") or len(signal) == 0 or sample_rate <= 0:
            processing_time = round(time.time() - start_time, 2)
            reason = metadata.get("decode_error") or "Unsupported or empty audio stream."
            return DetectionOutput(
                result="SUSPICIOUS",
                confidence=50.0,
                authenticity_score=50.0,
                risk_level="MEDIUM",
                model_name=self.model_name,
                model_version=self.model_version,
                model_mode=self.mode,
                processing_time=processing_time,
                explanation_summary=(
                    f"Inconclusive audio analysis: {reason} "
                    "Upload an uncompressed WAV file or install ffmpeg for full spectral inspection."
                ),
                indicators=[
                    IndicatorResult(
                        name="Audio Decoding Unavailable",
                        category="preprocessing",
                        severity="MEDIUM",
                        confidence=50.0,
                        description=reason,
                        metric_value=f"Format: {metadata.get('format', 'UNKNOWN')}",
                    )
                ],
                frames=[],
                metadata={
                    **metadata,
                    "file_sha256": file_hash,
                    "original_filename": original_filename,
                },
                heatmap_path=None,
            )

        # 2. Extract Spectral Features (signal-only heuristic; no neural audio model is loaded)
        spectral_metrics = AudioFeatureExtractor.extract_spectral_features(signal, sample_rate)

        flatness_factor = min(1.0, max(0.0, spectral_metrics["spectral_flatness"] * 2.5))
        zcr_factor = min(1.0, max(0.0, spectral_metrics["zero_crossing_rate"] * 8.0))
        energy_var_factor = min(1.0, max(0.0, 1.0 - spectral_metrics["subband_energy_variance"] * 20.0))

        # Pure signal heuristic (0..100). Never uses file hash or random values.
        composite_score = (
            0.50 * (flatness_factor * 100.0) +
            0.30 * (zcr_factor * 100.0) +
            0.20 * (energy_var_factor * 100.0)
        )
        composite_score = max(5.0, min(90.0, composite_score))

        indicators: List[IndicatorResult] = []

        if composite_score >= 65.0:
            result = "SUSPICIOUS"
            risk_level = "MEDIUM"
            confidence = round(composite_score, 1)
            authenticity_score = round(100.0 - confidence, 1)
            explanation_summary = (
                "Heuristic spectral screening detected elevated spectral flatness and zero-crossing characteristics. "
                "Because no neural voice-clone model is enabled, treat this result as an inconclusive signal requiring review."
            )
            indicators.append(IndicatorResult(
                name="Elevated Spectral Flatness (Heuristic)",
                category="spectral",
                severity="MEDIUM",
                confidence=confidence,
                description="Higher spectral flatness can indicate synthetic vocoding, noise reduction, or heavy compression.",
                metric_value=f"Spectral Flatness: {spectral_metrics['spectral_flatness']}"
            ))
            indicators.append(IndicatorResult(
                name="Zero-Crossing Rate Profile",
                category="phase",
                severity="MEDIUM",
                confidence=round(min(85.0, confidence), 1),
                description="Zero-crossing rate measured across the decoded PCM waveform.",
                metric_value=f"ZCR: {spectral_metrics['zero_crossing_rate']}"
            ))
        elif composite_score >= 40.0:
            result = "SUSPICIOUS"
            risk_level = "MEDIUM"
            confidence = round(composite_score, 1)
            authenticity_score = round(100.0 - confidence, 1)
            explanation_summary = (
                "Acoustic spectral features fall in a moderate/inconclusive range. This heuristic check cannot "
                "distinguish lossy compression or filtering from synthetic speech."
            )
            indicators.append(IndicatorResult(
                name="Moderate Spectral Variance (Heuristic)",
                category="spectral",
                severity="MEDIUM",
                confidence=confidence,
                description="Spectral metrics are consistent with either compressed real audio or filtered/synthetic speech.",
                metric_value=f"Flatness: {spectral_metrics['spectral_flatness']}"
            ))
        else:
            result = "AUTHENTIC"
            risk_level = "LOW"
            authenticity_score = round(100.0 - composite_score, 1)
            confidence = authenticity_score
            explanation_summary = (
                "Heuristic spectral screening found low flatness and natural energy variation. "
                "Note: no neural audio deepfake model is loaded, so this is a preliminary screening only."
            )
            indicators.append(IndicatorResult(
                name="Natural Spectral Envelope (Heuristic)",
                category="spectral",
                severity="LOW",
                confidence=confidence,
                description="Spectral flatness and energy variance fall within typical natural speech bounds.",
                metric_value=f"Centroid: {spectral_metrics['spectral_centroid']} Hz"
            ))

        # 3. Generate Audio Segments
        audio_segments = AudioExplainability.generate_audio_segments(
            spectral_metrics["segment_scores"], confidence
        )

        processing_time = round(time.time() - start_time, 2)

        all_metadata = {
            **metadata,
            **spectral_metrics,
            "file_sha256": file_hash,
            "original_filename": original_filename,
            "detector_note": "Signal-only heuristic spectral check (no neural audio deepfake model loaded).",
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
            frames=audio_segments,
            metadata=all_metadata,
            heatmap_path=None
        )
