
import re
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock

from app.models import User, StudentProfile, TeacherProfile, PersonDetails
from app.photo_storage import blob
from PIL import Image
from werkzeug.security import check_password_hash

def token(client, path):
    response = client.get(path)
    return re.search(rb'name="csrf_token"[^>]*value="([^"]+)"', response.data).group(1).decode()

def login(client, username="admin"):
    return client.post("/auth/login", data={
        "username": username, "password": "Prueba12345!",
        "csrf_token": token(client, "/auth/login")})

def test_create_student_and_account(client, app):
    login(client)
    path = "/people/students/new"
    response = client.post(path, data={
        "csrf_token": token(client, path), "existing_user_id": "0",
        "full_name": "Ana Ejemplo", "code": "MAT-NEW",
        "email": "ana@example.com", "username": "ana_ejemplo",
        "password": "ClaveSegura123!", "guardian1_name": "Tutor de Ana",
    }, follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        user = User.query.filter_by(username="ana_ejemplo").one()
        assert user.role == "student"
        assert check_password_hash(user.password_hash, "ClaveSegura123!")
        assert StudentProfile.query.filter_by(user_id=user.id).one().code == "MAT-NEW"
        assert PersonDetails.query.filter_by(user_id=user.id).one().guardian1_name == "Tutor de Ana"

def test_duplicate_rolls_back(client, app):
    login(client)
    path = "/people/teachers/new"
    payload = {"existing_user_id": "0", "full_name": "Profesor Uno", "code": "DOC-1",
        "email": "profesor@example.com", "username": "profesor_uno", "password": "ClaveSegura123!"}
    client.post(path, data={**payload, "csrf_token": token(client, path)})
    payload.update({"email": "otro@example.com", "username": "profesor_dos"})
    response = client.post(path, data={**payload, "csrf_token": token(client, path)})
    assert b"existe" in response.data
    with app.app_context():
        assert TeacherProfile.query.count() == 1
        assert User.query.filter_by(username="profesor_dos").first() is None

def test_student_cannot_access_people(client):
    login(client, "student")
    assert client.get("/people/students").status_code == 403


def test_photo_blob_access_requires_authorization(client, app, monkeypatch):
    app.config["PHOTO_STORAGE"] = "blob"
    put = Mock()
    get = Mock()
    monkeypatch.setattr(blob, "put_blob", put)
    monkeypatch.setattr(blob, "get_blob", get)
    image = BytesIO()
    Image.new("RGB", (16, 16)).save(image, "PNG")
    image.seek(0)

    login(client)
    path = "/people/students/new"
    response = client.post(path, data={
        "csrf_token": token(client, path), "existing_user_id": "0",
        "full_name": "Estudiante Foto", "code": "MAT-FOTO",
        "email": "foto@example.com", "username": "ficha_foto",
        "password": "ClaveSegura123!", "photo": (image, "foto.png"),
    })
    assert response.status_code == 302
    with app.app_context():
        user_id = User.query.filter_by(username="ficha_foto").one().id
        filename = PersonDetails.query.filter_by(user_id=user_id).one().photo_filename
    pathname = f"profile_photos/{filename}"
    jpeg = put.call_args.args[1]
    put.assert_called_once_with(pathname, jpeg, access="private", content_type="image/jpeg")
    assert Image.open(BytesIO(jpeg)).format == "JPEG"
    get.return_value = SimpleNamespace(body=jpeg)

    photo_path = f"/people/photos/{user_id}"
    with app.test_client() as student_client:
        login(student_client, "student")
        assert student_client.get(photo_path).status_code == 403
    get.assert_not_called()

    response = client.get(photo_path)
    assert response.data == jpeg
    assert "no-store" in response.headers["Cache-Control"]
    get.assert_called_once_with(pathname, access="private")
