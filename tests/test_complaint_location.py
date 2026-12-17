import math

from PIL import ExifTags

from app import create_app
from routes import resident as resident_routes
from routes.resident import GPS_TAGS_BY_NAME, _extract_exif_gps


class FakeExif:
    def __init__(self, gps_info):
        self.gps_info = gps_info

    def get_ifd(self, ifd):
        assert ifd == ExifTags.IFD.GPSInfo
        return self.gps_info


class FakeImage:
    def __init__(self, gps_info):
        self.gps_info = gps_info

    def getexif(self):
        return FakeExif(self.gps_info)


def test_exif_gps_extracts_southern_and_western_coordinates():
    gps_info = {
        GPS_TAGS_BY_NAME["GPSLatitude"]: (12, 30, 0),
        GPS_TAGS_BY_NAME["GPSLatitudeRef"]: "S",
        GPS_TAGS_BY_NAME["GPSLongitude"]: (45, 15, 0),
        GPS_TAGS_BY_NAME["GPSLongitudeRef"]: "W",
    }

    assert _extract_exif_gps(FakeImage(gps_info)) == (-12.5, -45.25)


def test_exif_gps_ignores_missing_or_invalid_coordinates():
    assert _extract_exif_gps(FakeImage({})) is None
    assert _extract_exif_gps(
        FakeImage({
            GPS_TAGS_BY_NAME["GPSLatitude"]: (91, 0, 0),
            GPS_TAGS_BY_NAME["GPSLatitudeRef"]: "N",
            GPS_TAGS_BY_NAME["GPSLongitude"]: (45, 0, 0),
            GPS_TAGS_BY_NAME["GPSLongitudeRef"]: "E",
        })
    ) is None
    assert _extract_exif_gps(
        FakeImage({
            GPS_TAGS_BY_NAME["GPSLatitude"]: (math.nan, 0, 0),
            GPS_TAGS_BY_NAME["GPSLatitudeRef"]: "N",
            GPS_TAGS_BY_NAME["GPSLongitude"]: (45, 0, 0),
            GPS_TAGS_BY_NAME["GPSLongitudeRef"]: "E",
        })
    ) is None


def test_complaint_submission_uses_gps_without_manual_address(monkeypatch):
    app = create_app()
    app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)
    client = app.test_client()
    saved_complaint = {}

    def save_complaint(**values):
        saved_complaint.update(values)
        return "CC-TEST1234"

    monkeypatch.setattr(resident_routes, "create_complaint", save_complaint)
    monkeypatch.setattr(resident_routes, "log_action", lambda **values: None)

    # The auth decorators re-validate the session against the DB, so the
    # test needs a real (temporary) user row instead of a fake id.
    from database import get_db

    with get_db() as db:
        cursor = db.execute(
            """
            INSERT INTO users (name, email, password_hash, phone, role)
            VALUES ('Location Test', 'loctest@example.com', 'x', '1', 'resident')
            """
        )
        test_user_id = cursor.lastrowid

    try:
        with client.session_transaction() as session:
            session["user_id"] = test_user_id
            session["user_role"] = "resident"

        page = client.get("/complaints/submit")
        html = page.get_data(as_text=True)
        assert page.status_code == 200
        assert 'id="complaintMap"' not in html
        assert 'id="address"' in html  # manual-address fallback field
        assert 'id="captureLocationButton"' in html

        response = client.post(
            "/complaints/submit",
            data={
                "category": "Road",
                "description": "A damaged road needs repair.",
                "ward_area": "Ward 12",
                "latitude": "15.1394",
                "longitude": "76.9214",
            },
        )

        assert response.status_code == 302
        assert saved_complaint["latitude"] == 15.1394
        assert saved_complaint["longitude"] == 76.9214
        assert saved_complaint["address"] == "GPS coordinates: 15.139400, 76.921400"
    finally:
        with get_db() as db:
            db.execute("DELETE FROM users WHERE id = ?", (test_user_id,))
