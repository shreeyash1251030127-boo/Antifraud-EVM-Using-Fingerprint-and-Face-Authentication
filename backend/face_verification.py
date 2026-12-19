"""Face verification with OpenCV's YuNet detector + SFace recogniser.

What this does (and does not do):
* YuNet finds the face. SFace turns the aligned face into a 128-number
  "embedding". Two embeddings are compared with cosine similarity.
  A similarity >= FACE_THRESHOLD (0.363, the OpenCV Zoo value) counts as the same person.
* This is real face *matching*, but it is NOT liveness detection: a clear
  photo or video of the voter on another screen may be accepted.
  It is suitable for a college demonstration, not for official elections.
* Only embeddings are stored (encrypted with Fernet). Frames are processed in
  memory and never written to disk.
"""
import base64
import threading

import numpy as np

DETECTOR_FILE = "face_detection_yunet_2023mar.onnx"
RECOGNIZER_FILE = "face_recognition_sface_2021dec.onnx"
METHOD = "OpenCV YuNet + SFace (128-d embedding, cosine similarity)"


class FaceError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


class FaceService:
    def __init__(self, model_dir, fernet_key, threshold=0.363):
        from cryptography.fernet import Fernet
        self.model_dir = model_dir
        self.threshold = threshold
        self._fernet = Fernet(fernet_key.encode() if isinstance(fernet_key, str) else fernet_key)
        self._lock = threading.Lock()
        self._detector = None
        self._recognizer = None

    # ---------------------------------------------------------------- models
    def models_present(self):
        return all((self.model_dir / f).exists() and (self.model_dir / f).stat().st_size > 10_000
                   for f in (DETECTOR_FILE, RECOGNIZER_FILE))

    def status(self):
        try:
            import cv2
            has_cv = hasattr(cv2, "FaceDetectorYN") and hasattr(cv2, "FaceRecognizerSF")
            version = cv2.__version__
        except ImportError:
            has_cv, version = False, ""
        present = self.models_present()
        if not has_cv:
            msg = "OpenCV 4.8 or newer is required (pip install -U opencv-python)."
        elif not present:
            msg = "Model files missing. Run: python download_models.py"
        else:
            msg = "Ready"
        return {"ready": bool(has_cv and present), "opencv": version, "models_present": present,
                "threshold": self.threshold, "method": METHOD, "message": msg}

    def _load(self):
        import cv2
        with self._lock:
            if self._detector is None:
                if not self.status()["ready"]:
                    raise FaceError("MODELS_MISSING", self.status()["message"])
                self._detector = cv2.FaceDetectorYN.create(
                    str(self.model_dir / DETECTOR_FILE), "", (320, 320), 0.85, 0.3, 5000)
                self._recognizer = cv2.FaceRecognizerSF.create(str(self.model_dir / RECOGNIZER_FILE), "")

    # ----------------------------------------------------------------- image
    @staticmethod
    def decode_image(data_url):
        import cv2
        if not isinstance(data_url, str) or "," not in data_url:
            raise FaceError("BAD_IMAGE", "No image received.")
        head, payload = data_url.split(",", 1)
        if not head.startswith("data:image/") or len(payload) > 5_500_000:
            raise FaceError("BAD_IMAGE", "Image format or size not accepted.")
        try:
            raw = base64.b64decode(payload, validate=True)
        except Exception:
            raise FaceError("BAD_IMAGE", "Image data is corrupted.")
        img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            raise FaceError("BAD_IMAGE", "Could not read the image.")
        h, w = img.shape[:2]
        if w < 160 or h < 120 or w > 4000 or h > 4000:
            raise FaceError("BAD_IMAGE", "Image size is not supported.")
        return img

    def embed(self, img):
        """Return a unit-length 128-d vector, or raise FaceError with a clear reason."""
        import cv2
        self._load()
        if float(img.mean()) < 35:
            raise FaceError("TOO_DARK", "The picture is too dark. Add more light in front of you.")
        h, w = img.shape[:2]
        with self._lock:
            try:
                self._detector.setInputSize((w, h))
                _, faces = self._detector.detect(img)
                if faces is None or len(faces) == 0:
                    raise FaceError("NO_FACE", "No face found. Look at the camera and keep your face inside the frame.")
                if len(faces) > 1:
                    raise FaceError("MULTIPLE_FACES", "More than one face is visible. Only the voter should be in front of the camera.")
                face = faces[0]
                if face[2] < 90 or face[3] < 90:
                    raise FaceError("TOO_SMALL", "Move closer to the camera.")
                aligned = self._recognizer.alignCrop(img, face)
                feat = self._recognizer.feature(aligned).flatten().astype(np.float32)
            except cv2.error:
                raise FaceError("FACE_ENGINE_ERROR", "The face engine could not process this picture. Try again.")
        norm = float(np.linalg.norm(feat))
        if norm == 0:
            raise FaceError("NO_FACE", "Face could not be analysed. Try again.")
        return feat / norm

    @staticmethod
    def similarity(a, b):
        return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b)))

    def average(self, vectors):
        mean = np.mean(np.stack(vectors), axis=0)
        return (mean / np.linalg.norm(mean)).astype(np.float32)

    # ------------------------------------------------------------ protection
    def seal(self, vec):
        return self._fernet.encrypt(vec.astype(np.float32).tobytes())

    def unseal(self, blob):
        return np.frombuffer(self._fernet.decrypt(bytes(blob)), dtype=np.float32)
