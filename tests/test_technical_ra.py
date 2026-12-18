"""Pruebas para RA: ponderación, oportunidades, permisos y boletines acumulativos."""
import re

from app import db
from app.models import (
    Course, Enrollment, Grade, SchoolYear, Section, StudentProfile,
    TeacherProfile, TeachingAssignment, SectionHomeroomTeacher, TechnicalRA, TechnicalRAMark,
    TechnicalRAMarkAudit, User,
)
from werkzeug.security import generate_password_hash
from test_grading import login, csrf


def setup_ra(app):
    with app.app_context():
        y = SchoolYear(name="2026-2027")
        grade = Grade(name="4to de Secundaria")
        db.session.add_all([y, grade])
        db.session.flush()
        section = Section(name="A", grade_id=grade.id, year_id=y.id)
        course = Course(name="Tecnologías Digitales", code="TEC-DIG", kind="technical")
        teacher = User(
            username="tecnico", email="tecnico@example.test",
            full_name="Docente RA", role="teacher",
            password_hash=generate_password_hash("Prueba12345!", method="scrypt"),
        )
        db.session.add_all([section, course, teacher])
        db.session.flush()
        tp = TeacherProfile(user_id=teacher.id, code="DOC-RA")
        stud = db.session.query(User).filter_by(username="student").one()
        sp = StudentProfile(user_id=stud.id, code="EST-RA")
        db.session.add_all([tp, sp])
        db.session.flush()
        enrollment = Enrollment(student_id=sp.id, section_id=section.id, numero_orden=5)
        assignment = TeachingAssignment(teacher_id=tp.id, section_id=section.id, course_id=course.id)
        db.session.add_all([
            enrollment, assignment,
            SectionHomeroomTeacher(section_id=section.id, teacher_id=tp.id,
                                   teacher_name="Docente RA"),
        ])
        db.session.commit()
        return assignment.id, enrollment.id, section.id


def configure(client, aid, weights=(10, 90)):
    url = f"/grading/technical/{aid}"
    payload = {"csrf_token": csrf(client, url), "action": "configure",
               "ra_count": str(len(weights))}
    payload.update({f"maximum_{index}": str(weight)
                    for index, weight in enumerate(weights, 1)})
    return client.post(url, data=payload, follow_redirects=True)


def test_ra_configuration_and_technical_access(client, app):
    aid, eid, _ = setup_ra(app)
    login(client, "tecnico")
    assert client.get(f"/grading/technical/{aid}").status_code == 200
    bad = configure(client, aid, (20, 20))
    assert "deben sumar 100" in bad.get_data(as_text=True)
    with app.app_context():
        assert db.session.query(TechnicalRA).count() == 0
    response = configure(client, aid, (10, 90))
    assert response.status_code == 200
    assert "100/100" in response.get_data(as_text=True)
    with app.app_context():
        assert [ra.maximum for ra in db.session.query(TechnicalRA).order_by(TechnicalRA.number)] == [10, 90]


def test_ra_marks_sequence_audit_period_reports(client, app):
    aid, eid, sid = setup_ra(app)
    login(client, "tecnico")
    configure(client, aid)
    url = f"/grading/technical/{aid}"
    with app.app_context():
        ra1, ra2 = db.session.query(TechnicalRA).order_by(TechnicalRA.number).all()
        id1, id2 = ra1.id, ra2.id

    response = client.post(url, data={
        "csrf_token": csrf(client, url), "action": "save", "period": "1",
        f"ra_{eid}_{id1}_1": "8",
        f"ra_{eid}_{id2}_1": "55",
    }, follow_redirects=True)
    assert response.status_code == 200
    assert "2 cambio(s)" in response.get_data(as_text=True)
    p1 = client.get(f"/grading/reports/section/{sid}?period=1").get_data(as_text=True)
    assert "8/10" in p1 and "55/90" in p1 and "63/100 (parcial)" in p1
    assert "<strong>N.º de orden:</strong> 5" in p1
    with app.app_context():
        assert db.session.query(TechnicalRAMarkAudit).count() == 2

    response = client.post(url, data={
        "csrf_token": csrf(client, url), "action": "save", "period": "2",
        f"ra_{eid}_{id2}_2": "70",
    }, follow_redirects=True)
    assert "1 cambio(s)" in response.get_data(as_text=True)
    # P1 no debe anticipar la segunda oportunidad guardada en P2.
    p1_again = client.get(f"/grading/reports/section/{sid}?period=1").get_data(as_text=True)
    p2 = client.get(f"/grading/reports/section/{sid}?period=2").get_data(as_text=True)
    assert "70/90" not in p1_again
    assert "55/90" in p1_again
    assert "70/90" in p2 and "78/100" in p2
    with app.app_context():
        assert db.session.query(TechnicalRAMark).count() == 3
        assert db.session.query(TechnicalRAMarkAudit).count() == 3
    # No se permite reconfigurar RA que ya tienen notas.
    blocked = configure(client, aid, (50, 50))
    assert "bloqueada" in blocked.get_data(as_text=True) or "No puedes modificar" in blocked.get_data(as_text=True)
    with app.app_context():
        assert [ra.maximum for ra in db.session.query(TechnicalRA).order_by(TechnicalRA.number)] == [10, 90]


def test_ra_invalid_scores_and_skipped_opportunity(client, app):
    aid, eid, _ = setup_ra(app)
    login(client, "tecnico")
    configure(client, aid)
    url = f"/grading/technical/{aid}"
    with app.app_context():
        id1, id2 = [ra.id for ra in db.session.query(TechnicalRA).order_by(TechnicalRA.number)]
    for bad in ("NC", "11", "7.5", "-1", "1e1"):
        response = client.post(url, data={
            "csrf_token": csrf(client, url), "action": "save", "period": "1",
            f"ra_{eid}_{id1}_1": bad,
        }, follow_redirects=True)
        assert response.status_code == 200
        with app.app_context():
            assert db.session.query(TechnicalRAMark).count() == 0
    # Sin nota anterior no se puede registrar una recuperación.
    client.post(url, data={
        "csrf_token": csrf(client, url), "action": "save", "period": "2",
        f"ra_{eid}_{id2}_2": "75",
    }, follow_redirects=True)
    with app.app_context():
        assert db.session.query(TechnicalRAMark).count() == 0
    # La especial sigue reservada para P4.
    client.post(url, data={
        "csrf_token": csrf(client, url), "action": "save", "period": "1",
        f"ra_{eid}_{id2}_1": "60", f"ra_{eid}_{id2}_2": "61",
        f"ra_{eid}_{id2}_3": "62", f"ra_{eid}_{id2}_4": "70",
    }, follow_redirects=True)
    with app.app_context():
        assert db.session.query(TechnicalRAMark).count() == 0


def test_recovery_requires_immediately_previous_score_below_threshold(client, app):
    aid, eid, _ = setup_ra(app)
    login(client, "tecnico")
    configure(client, aid, (15, 85))
    url = f"/grading/technical/{aid}"
    with app.app_context():
        ra_id = db.session.query(TechnicalRA).filter_by(number=1).one().id

    def save(period, *scores):
        data = {f"ra_{eid}_{ra_id}_{index}": score for index, score in enumerate(scores, 1)}
        return client.post(url, data={
            "csrf_token": csrf(client, url), "action": "save", "period": str(period), **data,
        }, follow_redirects=True).text

    assert "inferior al 70 %" in save(1, "11", "10")
    zero = save(1, "0")
    assert "0/100" in zero
    second = re.search(rf'<input[^>]+name="ra_{eid}_{ra_id}_2"[^>]+>', zero).group()
    third = re.search(rf'<input[^>]+name="ra_{eid}_{ra_id}_3"[^>]+>', zero).group()
    assert "disabled" not in second and "disabled" in third
    assert "2 cambio(s)" in save(2, "0", "10", "9")
    # Ya existe una recuperación y subir la anterior invalidaría su registro.
    assert "Borra primero la recuperación posterior" in save(2, "11")
    # El especial puede ser inferior al mínimo y conservar su nota numérica.
    result = save(4, "0", "10", "9", "8")
    assert "1 cambio(s)" in result and "8/100" in result
    with app.app_context():
        assert [(m.score, m.period_number, m.is_nc) for m in
                TechnicalRAMark.query.filter_by(ra_id=ra_id).order_by(TechnicalRAMark.attempt)] == [
            (0, 1, False), (10, 2, False), (9, 2, False), (8, 4, False),
        ]


def test_exact_threshold_locks_next_recovery(client, app):
    aid, eid, _ = setup_ra(app)
    login(client, "tecnico")
    configure(client, aid)
    url = f"/grading/technical/{aid}"
    with app.app_context():
        ra_id = db.session.query(TechnicalRA).filter_by(number=1).one().id
    prefix = f"ra_{eid}_{ra_id}"
    token = csrf(client, url)
    payload = {"csrf_token": token, "action": "save", "period": "1"}
    response = client.post(url, data={**payload, f"{prefix}_1": "6", f"{prefix}_2": "7"},
                           follow_redirects=True).text
    assert re.search(rf'<input[^>]+name="{prefix}_3"[^>]+disabled', response)
    response = client.post(url, data={**payload, f"{prefix}_3": "8"}, follow_redirects=True)
    assert "inferior al 70 %" in response.text
    with app.app_context():
        assert TechnicalRAMark.query.count() == 2


def test_legacy_nc_is_blank_and_replaced_only_with_a_real_score(client, app):
    aid, eid, sid = setup_ra(app)
    login(client, "tecnico")
    configure(client, aid)
    url = f"/grading/technical/{aid}"
    with app.app_context():
        ra1, ra2 = TechnicalRA.query.order_by(TechnicalRA.number).all()
        id1, id2 = ra1.id, ra2.id
        actor_id = User.query.filter_by(username="tecnico").one().id
        db.session.add_all([
            TechnicalRAMark(ra_id=id2, enrollment_id=eid, attempt=1, period_number=1,
                            is_nc=True, updated_by_id=actor_id),
            TechnicalRAMark(ra_id=id2, enrollment_id=eid, attempt=2, period_number=2,
                            score=70, updated_by_id=actor_id),
        ])
        db.session.commit()
    token = csrf(client, url)
    response = client.post(url, data={
        "csrf_token": token, "action": "save", "period": "1",
        f"ra_{eid}_{id1}_1": "8", f"ra_{eid}_{id2}_1": "",
    }, follow_redirects=True)
    assert "1 cambio(s)" in response.text
    assert 'value="NC"' not in response.text
    assert "70/90" in client.get(f"/grading/reports/section/{sid}?period=2").text
    with app.app_context():
        assert TechnicalRAMark.query.filter_by(ra_id=id2, attempt=1).one().is_nc
    response = client.post(url, data={
        "csrf_token": token, "action": "save", "period": "1", f"ra_{eid}_{id2}_1": "50",
    }, follow_redirects=True)
    assert "1 cambio(s)" in response.text
    with app.app_context():
        historical = TechnicalRAMarkAudit.query.filter_by(ra_id=id2, attempt=1).one()
        assert historical.old_value == "NC" and historical.new_value == "50"


def test_ra_permissions_and_no_legacy_technical_route(client, app):
    aid, _, _ = setup_ra(app)
    login(client, "student")
    assert client.get(f"/grading/technical/{aid}").status_code == 403
    with client.session_transaction() as sess:
        sess.clear()
    login(client, "admin")
    response = client.get(f"/grading/assignment/{aid}")
    assert response.status_code == 302
    assert f"/grading/technical/{aid}" in response.headers["Location"]
