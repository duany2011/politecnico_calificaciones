import re
from decimal import Decimal

from app import db
from app.grade_columns import GRADE_COLUMNS
from app.models import (
    ChangeLog, Enrollment, GradeColumnLock, GradeEntry, OfficialGrade, OfficialGradeAudit,
    SchoolYear, Section, TeachingAssignment,
)
from test_grading import csrf, login, setup


def save_policy(client, year_id, editable, previous=(), token=None):
    url = f"/admin/grade-columns?year_id={year_id}"
    return client.post(url, data={
        "csrf_token": token or csrf(client, url),
        "editable": editable,
        "previous_locks": ",".join(sorted(previous)),
    }, follow_redirects=True)


def switch_user(client, username):
    client.post("/auth/logout", data={"csrf_token": csrf(client, "/dashboard")})
    login(client, username)


def test_official_column_locks_and_partial_grade_updates(client, app):
    assignment_id, enrollment_id, _, _ = setup(app)
    url = f"/grading/official/{assignment_id}"
    correction_url = f"{url}?correccion=1"
    p1 = f"n_{enrollment_id}_1_1_P"
    rp1 = f"n_{enrollment_id}_1_1_RP"
    p2 = f"n_{enrollment_id}_1_2_P"
    with app.app_context():
        assignment = db.session.get(TeachingAssignment, assignment_id)
        assignment.section.grade.name = "3ro"
        year_id = assignment.section.year_id
        db.session.commit()

    login(client)
    client.post(url, data={"csrf_token": csrf(client, url), p1: "65", p2: "81"})
    response = save_policy(client, year_id, ["RP1", "P2"])
    assert "Control de calificaciones guardado" in response.text
    switch_user(client, "profesor")

    page = client.get(url).text
    assert "Columnas habilitadas" in page
    assert len(re.findall(r'<input[^>]+disabled[^>]+name="n_\d+_[1-4]_1_P"', page)) == 4
    assert len(re.findall(r'<input[^>]+disabled[^>]+name="n_\d+_0_0_(?:CEC|CEX|ESP)"', page)) == 3
    assert re.search(rf'name="{p1}"\s+value="65"', page)
    assert client.get("/admin/grade-columns").status_code == 403
    token = csrf(client, url)
    assert save_policy(client, year_id, list(GRADE_COLUMNS), token=token).status_code == 403
    assert "1 cambio(s)" in client.post(
        url, data={"csrf_token": token, rp1: "78"}, follow_redirects=True,
    ).text
    for forged in ("100", ""):
        response = client.post(url, data={"csrf_token": token, p1: forged, p2: "99"},
                               follow_redirects=True)
        assert "columna bloqueada" in response.text
    assert "Activar modo de corrección" not in client.get(correction_url).text
    assert "columna bloqueada" in client.post(
        correction_url, data={"csrf_token": token, p1: "66"}, follow_redirects=True,
    ).text
    with app.app_context():
        grades = {(row.period_number, row.kind): row.score for row in OfficialGrade.query.all()}
        assert grades == {(1, "P"): Decimal(65), (1, "RP"): Decimal(78), (2, "P"): Decimal(81)}
        assert OfficialGradeAudit.query.count() == 3

    switch_user(client, "admin")
    disabled_p1 = rf'<input[^>]+disabled[^>]+name="{p1}"'
    regular = client.get(url).text
    assert re.search(disabled_p1, regular)
    assert "Activar modo de corrección" in regular
    token = csrf(client, url)
    assert "columna bloqueada" in client.post(
        url, data={"csrf_token": token, p1: "66"}, follow_redirects=True,
    ).text
    correction = client.get(correction_url).text
    assert not re.search(disabled_p1, correction)
    assert f'action="{correction_url}"' in correction
    response = client.post(correction_url, data={"csrf_token": token, p1: "67"}, follow_redirects=True)
    assert "1 cambio(s)" in response.text
    assert re.search(disabled_p1, response.text)
    with app.app_context():
        assert OfficialGrade.query.filter_by(period_number=1, kind="P").one().score == 67


def test_policy_is_per_year_and_audited(client, app):
    assignment_id, enrollment_id, component_id, _ = setup(app)
    with app.app_context():
        assignment = db.session.get(TeachingAssignment, assignment_id)
        year_id = assignment.section.year_id
        year = SchoolYear(name="2027-2028")
        section = Section(name="A", year=year, grade_id=assignment.section.grade_id)
        db.session.add(section)
        db.session.flush()
        other_assignment = TeachingAssignment(section_id=section.id, course_id=assignment.course_id,
                                              teacher_id=assignment.teacher_id)
        enrollment = db.session.get(Enrollment, enrollment_id)
        db.session.add_all([other_assignment, Enrollment(section_id=section.id, student_id=enrollment.student_id)])
        db.session.commit()
        other_id = other_assignment.id
    url = f"/grading/assignment/{assignment_id}"
    field = f"score_{enrollment_id}_{component_id}"

    login(client)
    client.post(url, data={"csrf_token": csrf(client, url), field: "73"})
    save_policy(client, year_id, [])
    response = save_policy(client, year_id, list(GRADE_COLUMNS))
    assert "Otro administrador cambió este control" in response.text
    switch_user(client, "profesor")
    assert "Guardar calificaciones" not in client.get(url).text
    assert "Guardar calificaciones" in client.get(f"/grading/assignment/{other_id}").text
    assert "columna bloqueada" in client.post(
        url, data={"csrf_token": csrf(client, url), field: "88"}, follow_redirects=True,
    ).text

    switch_user(client, "admin")
    assert "Guardar calificaciones" not in client.get(url).text
    correction_url = f"{url}?correccion=1"
    assert "Guardar calificaciones" in client.get(correction_url).text
    response = client.post(correction_url, data={"csrf_token": csrf(client, correction_url), field: "74"},
                           follow_redirects=True)
    assert "1 cambio(s)" in response.text
    assert "Guardar calificaciones" not in response.text
    save_policy(client, year_id, ["P1"], previous=GRADE_COLUMNS)
    with app.app_context():
        assert GradeEntry.query.one().score == 74
        assert GradeColumnLock.query.count() == len(GRADE_COLUMNS) - 1
        events = ChangeLog.query.filter_by(entity="Control de calificaciones", record_id=year_id)
        assert events.filter_by(action="Bloqueo").count() == len(GRADE_COLUMNS)
        event = events.filter_by(action="Desbloqueo").one()
        assert event.actor.username == "admin"
        assert event.changed_at and "P1" in event.summary
    switch_user(client, "profesor")
    assert "Guardar calificaciones" in client.get(url).text
    # Una hoja abierta antes del desbloqueo puede omitir el campo deshabilitado.
    client.post(url, data={"csrf_token": csrf(client, url)})
    with app.app_context():
        assert GradeEntry.query.one().score == 74
