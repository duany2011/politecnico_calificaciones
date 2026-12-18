from html import unescape

import pytest

from app import db
from app.models import Course, Section, TeachingAssignment, User
from test_grading import csrf, login, setup


def test_admin_assignment_filters_and_return_after_save(client, app):
    assignment_id, enrollment_id, component_id, course_id = setup(app)
    with app.app_context():
        assignment = db.session.get(TeachingAssignment, assignment_id)
        section = assignment.section
        section_id = section.id
        other_section = Section(name="B", grade_id=section.grade_id, year_id=section.year_id)
        technical = Course(name="Informática", code="INF", kind="technical")
        db.session.add_all([other_section, technical])
        db.session.flush()
        another = TeachingAssignment(teacher_id=assignment.teacher_id,
                                     section_id=other_section.id, course_id=course_id)
        module = TeachingAssignment(teacher_id=assignment.teacher_id,
                                    section_id=section_id, course_id=technical.id)
        db.session.add_all([another, module])
        db.session.commit()
        another_id, module_id = another.id, module.id
        other_section_id, technical_id = other_section.id, technical.id

    login(client)
    index = "/grading/"
    section_page = client.get(f"{index}?section_id={section_id}").text
    assert "2 asignaciones" in section_page
    assert f"/grading/technical/{module_id}" in section_page
    assert f"/grading/assignment/{another_id}" not in section_page
    course_page = client.get(f"{index}?course_id={course_id}").text
    assert "2 asignaciones" in course_page
    assert course_page.count("Matemática · MAT</option>") == 1
    assert f'value="{other_section_id}" data-courses="{course_id}"' in course_page
    assert f"/grading/assignment/{another_id}" in course_page
    assert f"/grading/technical/{module_id}" not in course_page

    query = f"?section_id={section_id}&course_id={course_id}"
    page = unescape(client.get(index + query).text)
    assert "1 asignación" in page
    assert 'href="/grading/" class="btn btn-outline-secondary">Limpiar' in page
    sheet = f"/grading/assignment/{assignment_id}{query}"
    assert f'href="{sheet}"' in page
    response = client.post(sheet, data={
        "csrf_token": csrf(client, sheet), f"score_{enrollment_id}_{component_id}": "84",
    })
    assert response.location == sheet
    assert f'href="{index}{query}" data-back' in unescape(client.get(sheet).text)
    module_query = f"?section_id={section_id}&course_id={technical_id}"
    module_sheet = f"/grading/technical/{module_id}{module_query}"
    assert f'href="{module_sheet}"' in unescape(client.get(index + module_query).text)
    assert f'href="{index}{module_query}" data-back' in unescape(client.get(module_sheet).text)
    empty = client.get(f"{index}?section_id={other_section_id}&course_id={technical_id}")
    assert "No hay asignaciones que coincidan" in empty.text


@pytest.mark.parametrize("role", ["admin", "staff", "director", "academic_secretary", "teacher", "coordinator"])
def test_navigation_and_filters_follow_permissions(client, app, role):
    assignment_id, _, _, _ = setup(app)
    with app.app_context():
        user = User.query.filter_by(username="profesor").one()
        user.role = role
        db.session.commit()
    login(client, "profesor")
    page = client.get("/grading/?section_id=9999").text
    administrative = role in ("admin", "staff", "director", "academic_secretary")
    assert ('aria-label="Navegación administrativa"' in page) == administrative
    assert ('id="filter-section"' in page) == administrative
    assert ('id="filter-course"' in page) == administrative
    assert ("Control de calificaciones" in page) == (role == "admin")
    assert (f"/grading/assignment/{assignment_id}" in page) == (not administrative)
    if role == "staff":
        assert "/people/students" not in page
