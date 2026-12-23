import io
from pathlib import Path
from app.services.analysis_service import AnalysisService
from app.ai.preprocessing.audio_preprocessor import AudioPreprocessor
from app.ai.preprocessing.image_preprocessor import ImagePreprocessor
from app.ai.detectors.audio_detector import AudioDeepfakeDetector
from PIL import Image, PngImagePlugin


def test_uploads_static_mount_removed(client):
    res = client.get("/uploads/nonexistent.jpg")
    assert res.status_code == 404


def test_media_and_heatmap_require_auth(client):
    res_media = client.get("/api/analysis/media/fake.jpg")
    assert res_media.status_code == 401
    res_heatmap = client.get("/api/analysis/heatmaps/fake.png")
    assert res_heatmap.status_code == 401


def test_media_path_traversal_rejected(client):
    res_login = client.post("/api/auth/login", json={
        "email": "user@deepguard.ai",
        "password": "User@123456"
    })
    assert res_login.status_code == 200
    headers = {"Authorization": f"Bearer {res_login.json()['access_token']}"}

    res = client.get("/api/analysis/media/..%5Cmain.py", headers=headers)
    assert res.status_code in (400, 404)


def test_spoofed_html_upload_rejected(client):
    res_login = client.post("/api/auth/login", json={
        "email": "user@deepguard.ai",
        "password": "User@123456"
    })
    headers = {"Authorization": f"Bearer {res_login.json()['access_token']}"}

    upload_res = client.post(
        "/api/analysis/upload",
        files={"file": ("evil.html", b"<script>alert(1)</script>", "image/jpeg")},
        headers=headers,
    )
    assert upload_res.status_code == 400


def test_validate_magic_bytes_rejects_unknown_extension():
    assert AnalysisService.validate_magic_bytes(b"\xFF\xD8\xFF\xE0", ".html") is False
    assert AnalysisService.validate_magic_bytes(b"<svg></svg>", ".svg") is False
    assert AnalysisService.validate_magic_bytes(b"\xFF\xD8\xFF\xE0", ".jpg") is True


def test_audio_detector_ignores_file_hash_for_non_wav(tmp_path: Path):
    mp3_path = tmp_path / "sample.mp3"
    mp3_path.write_bytes(b"ID3\x03\x00\x00\x00\x00\x00\x00" + b"\x00" * 1024)

    signal, sr, meta = AudioPreprocessor.load_audio_signal(mp3_path)
    if not meta.get("audio_decoded"):
        assert len(signal) == 0
        assert sr == 0
        out = AudioDeepfakeDetector().detect(mp3_path, "sample.mp3")
        assert out.result == "SUSPICIOUS"
        assert out.model_mode == "heuristic"


def test_png_metadata_no_false_positive_on_generic_words(tmp_path: Path):
    img = Image.new("RGB", (64, 64), color=(80, 120, 160))
    info = PngImagePlugin.PngInfo()
    info.add_text("Comment", "Photo of next generation solar flux panel")
    out_path = tmp_path / "clean.png"
    img.save(out_path, pnginfo=info)

    _, _, meta = ImagePreprocessor.load_and_preprocess(out_path)
    assert meta["ai_metadata_tags"] == []


def test_camera_like_image_not_flagged_as_ai(tmp_path: Path):
    import numpy as np
    from app.ai.detectors.image_detector import ImageDeepfakeDetector

    rng = np.random.default_rng(7)
    img = np.zeros((1080, 1920, 3), dtype=np.float32)
    img[:600] = [110, 165, 225]
    img[600:] = [75, 120, 55]
    img += rng.normal(0, 6, img.shape)
    out_path = tmp_path / "camera_horizon.jpg"
    Image.fromarray(img.clip(0, 255).astype(np.uint8)).save(out_path, format="JPEG", quality=85)

    detector = ImageDeepfakeDetector()
    res = detector.detect(out_path, out_path.name)
    assert res.result == "AUTHENTIC"
    assert res.authenticity_score > res.metadata["ai_model_probability"]


def test_majority_class_verdict_rule(tmp_path: Path, monkeypatch):
    from app.ai.detectors import image_detector as mod

    img_path = tmp_path / "sample.jpg"
    Image.new("RGB", (64, 64), color=(100, 120, 140)).save(img_path, format="JPEG")
    detector = mod.ImageDeepfakeDetector()

    for fake_prob, expected in [(49.9, "AUTHENTIC"), (40.6, "AUTHENTIC"), (50.0, "SUSPICIOUS"), (50.1, "LIKELY_DEEPFAKE"), (82.0, "LIKELY_DEEPFAKE")]:
        monkeypatch.setattr(mod, "predict_ai_probability", lambda _img, p=fake_prob: p)
        res = detector.detect(img_path, img_path.name)
        assert res.result == expected, f"fake_prob={fake_prob} -> got {res.result}, expected {expected}"
