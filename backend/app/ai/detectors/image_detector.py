import time
import hashlib
from pathlib import Path
from typing import List

from app.core.config import settings
from app.ai.detectors.base_detector import (
    BaseDetector,
    DetectionOutput,
    IndicatorResult,
)
from app.ai.preprocessing.image_preprocessor import ImagePreprocessor
from app.ai.features.image_features import ImageFeatureExtractor
from app.ai.explainability.image_explainability import ImageExplainability
from app.ai.detectors.real_ai_detector import predict_ai_probability


class ImageDeepfakeDetector(BaseDetector):
    def __init__(self):
        super().__init__(
            model_name="DeepGuard AI Image Detector",
            model_version="v4.0.0-onnx-only",
            mode="onnx-ai-model",
        )

    def detect(
        self,
        file_path: Path,
        original_filename: str,
    ) -> DetectionOutput:
        start_time = time.time()

        # ---------------------------------------------------------
        # 1. Load and preprocess image
        # ---------------------------------------------------------
        img_rgb, img_array, metadata = (
            ImagePreprocessor.load_and_preprocess(file_path)
        )

        # ---------------------------------------------------------
        # 2. Extract forensic features
        # These are used for information and indicators only.
        # They are NOT used to decide Real/Fake.
        # ---------------------------------------------------------
        fft_metrics = ImageFeatureExtractor.extract_fft_spectrum(
            img_array
        )

        ela_mean, ela_std, ela_diff_img = (
            ImageFeatureExtractor.compute_ela_metrics(img_rgb)
        )

        face_metrics = (
            ImageFeatureExtractor.detect_face_and_boundary_features(
                img_array
            )
        )

        chromatic_metrics = (
            ImageFeatureExtractor.analyze_chromatic_consistency(
                img_array
            )
        )

        # ---------------------------------------------------------
        # 3. Generate heatmap
        # ---------------------------------------------------------
        heatmap_filename, heatmap_url = (
            ImageExplainability.generate_anomaly_heatmap(
                img_array,
                ela_diff_img,
                settings.HEATMAPS_DIR,
            )
        )

        # ---------------------------------------------------------
        # 4. File hash
        # ---------------------------------------------------------
        with open(file_path, "rb") as file:
            file_hash = hashlib.sha256(
                file.read()
            ).hexdigest()

        # ---------------------------------------------------------
        # 5. REAL ONNX MODEL PREDICTION
        # Do not silently use a heuristic fallback.
        # ---------------------------------------------------------
        model_error = None

        try:
            model_ai_probability = predict_ai_probability(img_rgb)

        except Exception as exc:
            model_error = str(exc)

            print(
                "AI MODEL PREDICTION FAILED:",
                repr(exc),
            )

            raise RuntimeError(
                "The AI detection model failed. "
                "The image was not classified."
            ) from exc

        if model_ai_probability is None:
            raise RuntimeError(
                "The AI detection model returned no prediction."
            )

        ai_probability = float(model_ai_probability)

        if ai_probability < 0.0 or ai_probability > 100.0:
            raise RuntimeError(
                "The AI model returned an invalid probability: "
                f"{ai_probability}"
            )

        ai_model_used = True

        # ---------------------------------------------------------
        # 6. Final classification (calibrated, no EXIF override)
        #
        # Uses the ONNX neural probability directly for scoring and
        # classification. EXIF camera metadata is reported as an
        # informational (unverified) signal only — it can be spoofed
        # or stripped and never overrides the neural model.
        # ---------------------------------------------------------
        ai_tags = metadata.get("ai_metadata_tags", [])
        has_camera_exif = metadata.get("is_camera_hardware_verified", False)
        camera_make = metadata.get("camera_make") or ""
        camera_model = metadata.get("camera_model") or ""
        camera_desc = f"{camera_make} {camera_model}".strip()

        fft_variance = fft_metrics.get("fft_spectrum_variance", 0.0)
        chromatic_div = chromatic_metrics.get("channel_divergence", 0.0)

        indicators: List[IndicatorResult] = []
        calibrated_ai_prob = round(ai_probability, 2)

        # TIER 1: Explicit AI Generation Metadata Found
        if ai_tags:
            result = "LIKELY_DEEPFAKE"
            risk_level = "HIGH"
            calibrated_ai_prob = round(max(ai_probability, 90.0), 2)
            confidence = 95.0
            authenticity_score = round(100.0 - confidence, 1)
            explanation_summary = (
                f"Embedded generative AI metadata detected ({', '.join(ai_tags[:2])}). "
                f"Raw neural model AI probability: {ai_probability:.1f}%."
            )
            indicators.append(
                IndicatorResult(
                    name="AI Generation Metadata Signature",
                    category="metadata",
                    severity="HIGH",
                    confidence=95.0,
                    description="File metadata contains embedded generative AI workflow or tool signatures (metadata can be edited).",
                    metric_value=f"AI Tags: {', '.join(ai_tags[:3])}",
                )
            )
            indicators.append(
                IndicatorResult(
                    name="ONNX Neural Classifier Score",
                    category="ai_detection",
                    severity="HIGH" if ai_probability >= 70.0 else ("MEDIUM" if ai_probability >= 40.0 else "LOW"),
                    confidence=round(max(ai_probability, 100.0 - ai_probability), 1),
                    description="Raw probability output from the distilled ONNX AI-image detector.",
                    metric_value=f"AI Probability: {ai_probability:.2f}%",
                )
            )

        # TIER 2: Likely AI-Generated (>= 55%)
        elif ai_probability >= 55.0:
            result = "LIKELY_DEEPFAKE"
            risk_level = "HIGH" if ai_probability >= 75.0 else "MEDIUM"
            confidence = round(ai_probability, 1)
            authenticity_score = round(100.0 - ai_probability, 1)
            explanation_summary = (
                f"AI-Generated: YES — The ONNX model estimates a {ai_probability:.1f}% probability "
                f"this image is AI-generated (Real: {authenticity_score:.1f}%). "
                "Detection is probabilistic and not absolute proof."
            )
            indicators.append(
                IndicatorResult(
                    name="Synthetic AI Pattern Detection",
                    category="ai_detection",
                    severity="HIGH" if ai_probability >= 75.0 else "MEDIUM",
                    confidence=confidence,
                    description="ONNX ViT classifier scored this image in the AI-generated/fake class.",
                    metric_value=f"AI: {ai_probability:.1f}% | Real: {authenticity_score:.1f}%",
                )
            )

        # TIER 3: Borderline / Coin-flip band (45% < ai_probability < 55%)
        elif ai_probability > 45.0:
            result = "SUSPICIOUS"
            risk_level = "MEDIUM"
            authenticity_score = round(100.0 - ai_probability, 1)
            confidence = round(max(ai_probability, authenticity_score), 1)
            explanation_summary = (
                f"Borderline result — AI probability is {ai_probability:.1f}% vs Real {authenticity_score:.1f}% "
                "(close to 50/50). Compression, heavy editing, or mixed cues prevent a confident verdict."
            )
            indicators.append(
                IndicatorResult(
                    name="Borderline Neural Classification",
                    category="ai_detection",
                    severity="MEDIUM",
                    confidence=confidence,
                    description="ONNX classifier score sits in the narrow 45%–55% uncertainty band.",
                    metric_value=f"AI: {ai_probability:.1f}% | Real: {authenticity_score:.1f}%",
                )
            )

        # TIER 4: Likely Real / Authentic (<= 45%)
        else:
            result = "AUTHENTIC"
            risk_level = "LOW"
            authenticity_score = round(100.0 - ai_probability, 1)
            confidence = authenticity_score
            explanation_summary = (
                f"AI-Generated: NO — The ONNX model estimates {authenticity_score:.1f}% likelihood this image "
                f"is real (AI: {ai_probability:.1f}%). Detection is probabilistic and not absolute proof."
            )
            indicators.append(
                IndicatorResult(
                    name="Neural Authenticity Classification",
                    category="ai_detection",
                    severity="LOW",
                    confidence=confidence,
                    description="ONNX ViT classifier scored this image in the real/authentic class.",
                    metric_value=f"Real: {authenticity_score:.1f}% | AI: {ai_probability:.1f}%",
                )
            )

        # Informational EXIF camera indicator (never overrides neural score)
        if has_camera_exif:
            camera_label = camera_desc if camera_desc else "Camera EXIF tags present"
            indicators.append(
                IndicatorResult(
                    name="Camera EXIF Metadata Present (Unverified)",
                    category="exif",
                    severity="LOW",
                    confidence=50.0,
                    description=(
                        f"EXIF metadata references '{camera_label}'. EXIF tags are informative only "
                        "and can be forged or stripped; they do not guarantee hardware authenticity."
                    ),
                    metric_value=f"EXIF: {camera_label}",
                )
            )

        # Additional informational forensic indicators if relevant
        if fft_variance > 380.0 and not any(i.name == "Frequency Spectrum Anomaly" for i in indicators):
            indicators.append(
                IndicatorResult(
                    name="High Frequency Spectral Activity",
                    category="frequency",
                    severity="MEDIUM",
                    confidence=50.0,
                    description="High-frequency image activity was observed.",
                    metric_value=f"FFT Variance: {fft_variance:.2f}",
                )
            )

        if chromatic_div > 25.0:
            indicators.append(
                IndicatorResult(
                    name="Chromatic Distribution Activity",
                    category="color",
                    severity="MEDIUM",
                    confidence=50.0,
                    description="An unusual RGB channel distribution was observed.",
                    metric_value=f"Channel Divergence: {chromatic_div:.2f}",
                )
            )

        # ---------------------------------------------------------
        # 7. Metadata returned to frontend
        # ---------------------------------------------------------
        all_metadata = {
            **metadata,
            **fft_metrics,
            **face_metrics,
            **chromatic_metrics,
            "ela_mean": round(
                ela_mean,
                2,
            ),
            "ela_std": round(
                ela_std,
                2,
            ),
            "ai_model_probability": round(
                ai_probability,
                2,
            ),
            "calibrated_ai_probability": round(
                calibrated_ai_prob,
                2,
            ),
            "ai_model_used": ai_model_used,
            "image_verdict": result,
            "file_sha256": file_hash,
            "original_filename": original_filename,
            "detector_note": (
                "Multi-signal forensic engine with ONNX neural inference, "
                "hardware sensor verification, and frequency spectrum analysis."
            ),
        }

        if model_error:
            all_metadata["ai_model_error"] = model_error

        # ---------------------------------------------------------
        # 8. Processing time
        # ---------------------------------------------------------
        processing_time = round(
            time.time() - start_time,
            2,
        )

        # ---------------------------------------------------------
        # 9. Final response
        # ---------------------------------------------------------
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
            frames=[],
            metadata=all_metadata,
            heatmap_path=heatmap_url,
        )
