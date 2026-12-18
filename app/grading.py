"""Etapa 4: evaluaciones configurables y notas con control de permisos."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from functools import wraps

from flask import Blueprint, abort, flash, has_request_context, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import joinedload

from app import db
from app.grade_columns import (
    GRADE_COLUMNS, grade_column_code, legacy_column_code, locked_grade_columns,
    synchronize_grade_changes,
)
from app.models import (
    Course, Enrollment, EvaluationComponent, GradeAudit, GradeEntry, Section,
    TeacherProfile, TeachingAssignment, OfficialGrade, OfficialGradeAudit,
    TechnicalRA, TechnicalRAMark, TechnicalRAMarkAudit,
    SchoolYearDirector, SectionHomeroomTeacher, READ_ONLY_ROLES, ADMINISTRATIVE_ROLES,
)

from app.report_order import ordenar_filas_boletin

grading_bp = Blueprint("grading", __name__, url_prefix="/grading")

def _clave_materia_tercero(nombre):
    # Orden de asignaturas del registro MINERD de 3.º.
    import unicodedata
    s = str(nombre or "").casefold()
    s = "".join(
        c for c in unicodedata.normalize("NFKD", s)
        if not unicodedata.combining(c)
    )
    if "lengua espanola" in s or "espanol" in s:
        return 0
    if "ingles" in s:
        return 1
    if "frances" in s:
        return 2
    if "matemat" in s:
        return 3
    if "social" in s:
        return 4
    if "natur" in s or ("cienc" in s and "fisic" in s):
        return 5
    if "artist" in s:
        return 6
    if "fisic" in s and "educacion" in s:
        return 7
    if "religio" in s or "formacion integral" in s:
        return 8
    return 99



def grades_access(fn):
    @wraps(fn)
    @login_required
    def wrapped(*args, **kwargs):
        if current_user.role != "teacher" and current_user.role not in ADMINISTRATIVE_ROLES:
            if not (current_user.role in READ_ONLY_ROLES and request.method in ("GET", "HEAD")):
                abort(403)
        return fn(*args, **kwargs)
    return wrapped


def teacher_visible_section_ids():
    """Secciones autorizadas para consulta, por asignación o encargaduría.

    No concede permisos para registrar notas de otros docentes.
    """
    profile = db.session.query(TeacherProfile).filter_by(user_id=current_user.id).first()
    if current_user.role != "teacher" or profile is None:
        return set()
    taught = db.session.query(TeachingAssignment.section_id).filter_by(
        teacher_id=profile.id).distinct().all()
    homeroom = db.session.query(SectionHomeroomTeacher.section_id).filter_by(
        teacher_id=profile.id).all()
    return {row[0] for row in taught} | {row[0] for row in homeroom}


def teacher_official_section_ids():
    """Secciones cuyo docente oficial es el usuario autenticado.

    Se consulta la asignación de encargaduría registrada, no las asignaturas
    impartidas ni una coincidencia por nombre.
    """
    if current_user.role != "teacher":
        return set()
    profile = db.session.query(TeacherProfile).filter_by(user_id=current_user.id).first()
    if profile is None:
        return set()
    rows = db.session.query(SectionHomeroomTeacher.section_id).filter_by(
        teacher_id=profile.id).all()
    return {row[0] for row in rows}


def allowed_assignment(assignment_id):
    assignment = db.get_or_404(TeachingAssignment, assignment_id)
    if current_user.role == "teacher":
        profile = db.session.query(TeacherProfile).filter_by(user_id=current_user.id).first()
        if not profile or profile.id != assignment.teacher_id:
            abort(403)
    return assignment


def grade_edit_policy(assignment):
    year_id = assignment.section.year_id
    if request.method == "POST":
        synchronize_grade_changes(year_id)
    locked = set(locked_grade_columns(year_id))
    correction_mode = bool(locked) and current_user.role == "admin" and request.args.get("correccion") == "1"
    return locked, correction_mode


def calculate_average(components, entries):
    """Devuelve None hasta tener todas las notas y ponderaciones que sumen 100."""
    if not components or sum(c.weight for c in components) != 100:
        return None
    if any(c.id not in entries for c in components):
        return None
    return (sum(entries[c.id] * Decimal(c.weight) for c in components)
            / Decimal(100)).quantize(Decimal("0.01"))


ASSIGNMENT_SHEETS = {"grading.sheet", "grading.official_sheet", "grading.technical_sheet"}


def assignment_filters():
    filters = {}
    for key in ("section_id", "course_id"):
        value = request.args.get(key, type=int)
        if value is not None and 0 < value <= 2147483647:
            filters[key] = value
    return filters


@grading_bp.url_defaults
def keep_assignment_filters(endpoint, values):
    """Conservar la selección al abrir, guardar y volver desde una hoja."""
    if not has_request_context() or request.endpoint not in ASSIGNMENT_SHEETS | {"grading.index"}:
        return
    if endpoint not in ASSIGNMENT_SHEETS and not (
        endpoint == "grading.index" and request.endpoint in ASSIGNMENT_SHEETS
    ):
        return
    if current_user.is_authenticated and current_user.role in ADMINISTRATIVE_ROLES:
        for key, value in assignment_filters().items():
            values.setdefault(key, value)


@grading_bp.route("/")
@grades_access
def index():
    q = db.session.query(TeachingAssignment).options(
        joinedload(TeachingAssignment.course),
        joinedload(TeachingAssignment.section).joinedload(Section.grade),
        joinedload(TeachingAssignment.section).joinedload(Section.year),
        joinedload(TeachingAssignment.teacher).joinedload(TeacherProfile.user),
    ).order_by(TeachingAssignment.id.desc())
    if current_user.role == "teacher":
        profile = db.session.query(TeacherProfile).filter_by(user_id=current_user.id).first()
        q = q.filter_by(teacher_id=profile.id if profile else -1)
    if current_user.role in ADMINISTRATIVE_ROLES:
        filters = assignment_filters()
        pairs = (db.session.query(Section, Course).select_from(TeachingAssignment)
                 .join(TeachingAssignment.section).join(TeachingAssignment.course)
                 .options(joinedload(Section.grade), joinedload(Section.year))
                 .distinct().order_by(Course.name, Course.code))
        section_courses, courses = {}, {}
        for section, course in pairs:
            section_courses.setdefault(section, []).append(course.id)
            courses[course.id] = course
        sections = sorted(section_courses, key=lambda s: (s.grade.name, s.name, s.year.name))
        return render_template(
            "grading/index.html", assignments=q.filter_by(**filters).all(),
            filters=filters, sections=sections, courses=courses.values(), section_courses=section_courses,
        )
    return render_template("grading/index.html", assignments=q.all())


@grading_bp.route("/assignment/<int:assignment_id>", methods=["GET", "POST"])
@grades_access
def sheet(assignment_id):
    assignment = allowed_assignment(assignment_id)
    if assignment.course.kind == "technical":
        return redirect(url_for("grading.technical_sheet", assignment_id=assignment.id))
    locked, correction_mode = grade_edit_policy(assignment)
    components = (db.session.query(EvaluationComponent)
                  .filter_by(course_id=assignment.course_id)
                  .order_by(EvaluationComponent.position, EvaluationComponent.id).all())
    locked_components = {c.id for c in components if legacy_column_code(c.name) in locked}
    correction_mode = correction_mode and bool(locked_components)
    enrollments = (db.session.query(Enrollment)
                   .filter_by(section_id=assignment.section_id).order_by(Enrollment.id).all())
    enrollment_ids = [e.id for e in enrollments]
    entries = (db.session.query(GradeEntry)
               .filter_by(assignment_id=assignment.id)
               .filter(GradeEntry.enrollment_id.in_(enrollment_ids)).all()) if enrollment_ids else []
    existing = {(e.enrollment_id, e.component_id): e for e in entries}
    if request.method == "POST":
        # Validar la hoja completa antes de modificar nada.
        updates = []
        for enrollment in enrollments:
            for component in components:
                key = f"score_{enrollment.id}_{component.id}"
                if key not in request.form:
                    continue
                if component.id in locked_components and not correction_mode:
                    flash("La hoja contiene una columna bloqueada. Revisa los permisos antes de guardar.", "warning")
                    return redirect(url_for("grading.sheet", assignment_id=assignment.id))
                raw = request.form[key].strip()
                old = existing.get((enrollment.id, component.id))
                if raw == "":
                    if old:
                        updates.append((enrollment, component, old, None))
                    continue
                try:
                    score = Decimal(raw)
                    if not raw.isascii() or not raw.isdigit() or not 0 <= score <= 100:
                        raise ValueError()
                except (InvalidOperation, ValueError):
                    flash(f"Nota inválida para {enrollment.student.user.full_name}, {component.name}. Usa 0–100 y máximo dos decimales.", "danger")
                    return redirect(url_for("grading.sheet", assignment_id=assignment.id))
                if old is None or old.score != score:
                    updates.append((enrollment, component, old, score))
        if not components:
            flash("Primero configura los períodos o RA.", "warning")
        else:
            try:
                for enrollment, component, old, score in updates:
                    old_score = old.score if old else None
                    if score is None:
                        db.session.delete(old)
                    elif old is None:
                        old = GradeEntry(enrollment_id=enrollment.id, assignment_id=assignment.id,
                                         component_id=component.id, score=score,
                                         updated_by_id=current_user.id)
                        db.session.add(old)
                        db.session.flush()
                    else:
                        old.score = score
                        old.updated_by_id = current_user.id
                    db.session.add(GradeAudit(
                        entry_id=old.id if old else None,
                        enrollment_id=enrollment.id, assignment_id=assignment.id,
                        component_id=component.id, old_score=old_score,
                        new_score=score, actor_id=current_user.id))
                db.session.commit()
                flash(f"Calificaciones guardadas. {len(updates)} cambio(s) registrado(s).", "success")
                return redirect(url_for("grading.sheet", assignment_id=assignment.id))
            except IntegrityError:
                db.session.rollback()
                flash("No fue posible guardar las calificaciones.", "danger")
    rows = []
    for enrollment in enrollments:
        scores = {c.id: existing[(enrollment.id, c.id)].score
                  for c in components if (enrollment.id, c.id) in existing}
        rows.append((enrollment, scores, calculate_average(components, scores)))
    return render_template("grading/sheet.html", assignment=assignment,
                           components=components, rows=rows,
                           locked_components=locked_components, correction_mode=correction_mode,
                           has_locked_columns=bool(locked_components),
                           weight_total=sum(c.weight for c in components))


@grading_bp.route("/course/<int:course_id>/components", methods=["GET", "POST"])
@grades_access
def components(course_id):
    if current_user.role not in ("admin", "director", "academic_secretary"):
        if not (current_user.role in READ_ONLY_ROLES and request.method in ("GET", "HEAD")):
            abort(403)
    course = db.get_or_404(Course, course_id)
    items = (db.session.query(EvaluationComponent).filter_by(course_id=course.id)
             .order_by(EvaluationComponent.position, EvaluationComponent.id).all())
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        raw_weight = request.form.get("weight", "")
        try:
            weight = int(raw_weight)
            if not 0 <= weight <= 100 or str(weight) != raw_weight.strip():
                raise ValueError()
        except ValueError:
            flash("La ponderación debe ser un entero entre 0 y 100.", "danger")
            return redirect(url_for("grading.components", course_id=course.id))
        if not name or len(name) > 80:
            flash("El nombre debe tener entre 1 y 80 caracteres.", "danger")
        elif sum(i.weight for i in items) + weight > 100:
            flash("La suma de ponderaciones no puede superar 100 %.", "danger")
        else:
            db.session.add(EvaluationComponent(course_id=course.id, name=name,
                                                weight=weight, position=len(items) + 1))
            try:
                db.session.commit()
                flash("Componente agregado.", "success")
                return redirect(url_for("grading.components", course_id=course.id))
            except IntegrityError:
                db.session.rollback()
                flash("Ya existe un componente con ese nombre.", "danger")
    return render_template("grading/components.html", course=course, items=items,
                           total=sum(i.weight for i in items))


@grading_bp.route("/component/<int:component_id>/delete", methods=["POST"])
@grades_access
def delete_component(component_id):
    if current_user.role != "admin":
        abort(403)
    item = db.get_or_404(EvaluationComponent, component_id)
    course_id = item.course_id
    if db.session.query(GradeEntry.id).filter_by(component_id=item.id).first():
        flash("No puedes eliminar un componente que ya tiene notas.", "danger")
    else:
        db.session.delete(item)
        db.session.commit()
        flash("Componente eliminado.", "success")
    return redirect(url_for("grading.components", course_id=course_id))



# --- Evaluación técnico-profesional por resultados de aprendizaje (RA) ---

def ra_recovery_available(score, maximum):
    return score is not None and score * 10 < maximum * 7


def ra_result(ra, marks, upto_period=4):
    """Primer intento aprobado o última nota registrada hasta el período indicado."""
    result = None
    for mark in sorted(marks, key=lambda item: item.attempt):
        if mark.period_number <= upto_period and mark.score is not None:
            result = mark.score
            if not ra_recovery_available(result, ra.maximum):
                break
    return result


def ra_visible(ra, marks, upto_period=4):
    score = ra_result(ra, marks, upto_period)
    return f"{score}/{ra.maximum}" if score is not None else ""


def technical_total(ras, marks_by_ra, upto_period=4):
    """La suma parcial no implica que el módulo esté aprobado."""
    results = [(ra_result(ra, marks_by_ra.get(ra.id, []), upto_period), ra.maximum) for ra in ras]
    recorded_scores = [score for score, _ in results if score is not None]
    total = sum(recorded_scores) if recorded_scores else None
    complete = sum(maximum for _, maximum in results) == 100 and all(
        score is not None and not ra_recovery_available(score, maximum) for score, maximum in results
    )
    return total, complete, ("RA completados" if complete and total >= 70 else "Pendiente")


def parse_technical_mark(raw, maximum):
    """Admite una nota entera entre cero y el valor del RA, o una casilla vacía."""
    raw = raw.strip()
    if raw == "":
        return None
    if not raw.isascii() or not raw.isdigit() or len(raw) > 3:
        raise ValueError("Escribe una nota entera.")
    score = int(raw)
    if not (0 <= score <= maximum):
        raise ValueError(f"La nota debe estar entre 0 y {maximum}.")
    return score


def validate_technical_sequence(previous_scores, scores, periods, maximum, chosen_period):
    for index in range(1, 4):
        changed = scores[index] != previous_scores[index]
        previous_changed = scores[index - 1] != previous_scores[index - 1]
        if not (changed or previous_changed):
            # Un registro histórico puede tener una nota posterior sin nota numérica previa.
            continue
        available = ra_recovery_available(scores[index - 1], maximum)
        if scores[index] is None:
            if changed and not (available or ra_recovery_available(previous_scores[index - 1], maximum)):
                raise ValueError("La recuperación está bloqueada. Registra primero la nota anterior.")
            if changed and index == 3 and chosen_period != 4:
                raise ValueError("La evaluación especial se modifica en el cuarto período.")
            continue
        if not available:
            if previous_changed and not changed:
                raise ValueError("Borra primero la recuperación posterior para cambiar la nota anterior.")
            raise ValueError("Para registrar una recuperación, la nota anterior debe ser inferior al 70 % del RA.")
        if index == 3 and periods[index] != 4:
            raise ValueError("La evaluación especial se registra en el cuarto período.")
        if periods[index] < periods[index - 1]:
            raise ValueError("El período de una recuperación no puede ser anterior al previo.")


@grading_bp.route("/technical/<int:assignment_id>", methods=["GET", "POST"])
@grades_access
def technical_sheet(assignment_id):
    assignment = allowed_assignment(assignment_id)
    if assignment.course.kind != "technical":
        abort(404)
    url = url_for("grading.technical_sheet", assignment_id=assignment.id)
    if request.method == "POST":
        # Serializa las escrituras de esta hoja antes de leer la cadena de oportunidades.
        connection = db.session.connection()
        if connection.dialect.name == "sqlite":
            connection.exec_driver_sql("BEGIN IMMEDIATE")
        else:
            db.session.query(TeachingAssignment.id).filter_by(id=assignment.id).with_for_update().one()
    ras = (db.session.query(TechnicalRA).filter_by(assignment_id=assignment.id)
           .order_by(TechnicalRA.number).all())
    enrollments = (db.session.query(Enrollment)
                   .filter_by(section_id=assignment.section_id)
                   .order_by(Enrollment.numero_orden.is_(None), Enrollment.numero_orden, Enrollment.id)
                   .all())
    eids = [enrollment.id for enrollment in enrollments]
    ra_ids = [ra.id for ra in ras]
    existing_marks = (db.session.query(TechnicalRAMark)
                      .filter(TechnicalRAMark.ra_id.in_(ra_ids),
                              TechnicalRAMark.enrollment_id.in_(eids)).all()) if ra_ids and eids else []
    lookup = {(mark.enrollment_id, mark.ra_id, mark.attempt): mark for mark in existing_marks}
    has_marks = bool(db.session.query(TechnicalRAMark.id).join(
        TechnicalRA, TechnicalRA.id == TechnicalRAMark.ra_id
    ).filter(TechnicalRA.assignment_id == assignment.id).first()) if ras else False

    if request.method == "POST":
        action = request.form.get("action")
        if action == "configure":
            if current_user.role not in ("admin", "teacher", "director", "academic_secretary"):
                abort(403)
            if has_marks:
                flash("No puedes modificar los valores de RA después de registrar notas. Solicita una revisión administrativa.", "danger")
                return redirect(url)
            try:
                raw_count = request.form.get("ra_count", "").strip()
                if not raw_count.isascii() or not raw_count.isdigit():
                    raise ValueError("Cantidad de RA inválida.")
                count = int(raw_count)
                if not 1 <= count <= 15:
                    raise ValueError("La cantidad de RA debe estar entre 1 y 15.")
                weights = []
                for n in range(1, count + 1):
                    raw_weight = request.form.get(f"maximum_{n}", "").strip()
                    if not raw_weight.isascii() or not raw_weight.isdigit() or not 1 <= int(raw_weight) <= 100:
                        raise ValueError(f"El valor de RA{n} debe ser entero entre 1 y 100.")
                    weights.append(int(raw_weight))
                if sum(weights) != 100:
                    raise ValueError(f"Los valores de RA suman {sum(weights)}; deben sumar 100.")
            except ValueError as exc:
                flash(str(exc), "danger")
                return redirect(url)
            try:
                for ra in ras:
                    db.session.delete(ra)
                db.session.flush()
                for n, maximum in enumerate(weights, 1):
                    db.session.add(TechnicalRA(assignment_id=assignment.id, number=n, maximum=maximum))
                db.session.commit()
                flash("RA configurados: total 100 puntos. No se borraron otras calificaciones.", "success")
            except IntegrityError:
                db.session.rollback()
                flash("No se pudo guardar la configuración de RA.", "danger")
            return redirect(url)

        if action != "save":
            abort(400)
        if not ras or sum(ra.maximum for ra in ras) != 100:
            flash("Primero configura los RA para que sumen 100 puntos.", "danger")
            return redirect(url)
        raw_period = request.form.get("period", "").strip()
        if raw_period not in ("1", "2", "3", "4"):
            flash("Selecciona un período válido.", "danger")
            return redirect(url)
        chosen_period = int(raw_period)
        changes = []
        # Valida la planilla completa antes de escribir una sola nota.
        try:
            for enrollment in enrollments:
                for ra in ras:
                    previous_scores, sequence, periods = [], [], []
                    for attempt in range(1, 5):
                        key = f"ra_{enrollment.id}_{ra.id}_{attempt}"
                        old = lookup.get((enrollment.id, ra.id, attempt))
                        # El valor no modificado conserva el período original.
                        old_value = old.score if old else None
                        # Campos omitidos por una solicitud parcial no borran notas.
                        new_value = (parse_technical_mark(request.form[key], ra.maximum)
                                     if key in request.form else old_value)
                        new_period = old.period_number if old and new_value == old_value else chosen_period
                        previous_scores.append(old_value)
                        sequence.append(new_value)
                        periods.append(new_period)
                        if old_value != new_value:
                            changes.append((enrollment, ra, attempt, old, old_value, new_value, new_period))
                    validate_technical_sequence(previous_scores, sequence, periods, ra.maximum, chosen_period)
        except ValueError as exc:
            flash(f"Revisa las notas: {exc}", "danger")
            return redirect(url)
        try:
            for enrollment, ra, attempt, old, old_value, new_value, new_period in changes:
                before_period = old.period_number if old else None
                before_value = "NC" if old and old.is_nc else old_value
                if new_value is None:
                    db.session.delete(old)
                elif old is None:
                    db.session.add(TechnicalRAMark(
                        ra_id=ra.id, enrollment_id=enrollment.id, attempt=attempt,
                        period_number=new_period,
                        score=new_value, updated_by_id=current_user.id))
                else:
                    old.score = new_value
                    old.is_nc = False
                    old.period_number = new_period
                    old.updated_by_id = current_user.id
                db.session.add(TechnicalRAMarkAudit(
                    ra_id=ra.id, enrollment_id=enrollment.id, attempt=attempt,
                    old_value=str(before_value) if before_value is not None else None,
                    new_value=str(new_value) if new_value is not None else None,
                    old_period=before_period,
                    new_period=new_period if new_value is not None else None,
                    actor_id=current_user.id))
            db.session.commit()
            flash(f"Calificaciones RA guardadas: {len(changes)} cambio(s).", "success")
        except IntegrityError:
            db.session.rollback()
            flash("No se pudieron guardar las calificaciones RA.", "danger")
        return redirect(url)

    rows = []
    for enrollment in enrollments:
        marks_by_ra = {
            ra.id: [lookup[(enrollment.id, ra.id, attempt)] for attempt in range(1, 5)
                    if (enrollment.id, ra.id, attempt) in lookup]
            for ra in ras
        }
        total, complete, status = technical_total(ras, marks_by_ra)
        rows.append((enrollment, marks_by_ra, total, complete, status))
    return render_template(
        "grading/technical.html", assignment=assignment, ras=ras, rows=rows,
        lookup=lookup, has_marks=has_marks, total_weight=sum(ra.maximum for ra in ras),
        recovery_available=ra_recovery_available,
    )


def official_calculate(values):
    """Devuelve PC1..PC4, CF y resultados de oportunidades posteriores.

    Las casillas vacías no equivalen a cero. La RP sustituye a P para el
    promedio únicamente cuando existe P y su valor es menor de 70.
    """
    pcs = []
    for group in range(1, 5):
        periods = []
        for period in range(1, 5):
            p = values.get((group, period, "P"))
            rp = values.get((group, period, "RP"))
            if p is None:
                periods = []
                break
            periods.append(rp if p < 70 and rp is not None else p)
        pcs.append((sum(periods) / Decimal(4)).quantize(Decimal("0.1")) if len(periods) == 4 else None)
    cf = None
    if all(x is not None for x in pcs):
        cf = (sum(pcs) / Decimal(4)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    cec = values.get((0, 0, "CEC"))
    cex = values.get((0, 0, "CEX"))
    esp = values.get((0, 0, "ESP"))
    ccf = ((cf + cec) / 2).quantize(Decimal("1"), rounding=ROUND_HALF_UP) if cf is not None and cf < 70 and cec is not None else None
    cexf = ((cf * Decimal("0.3") + cex * Decimal("0.7"))).quantize(Decimal("1"), rounding=ROUND_HALF_UP) if ccf is not None and ccf < 70 and cex is not None else None
    result = esp if cexf is not None and cexf < 70 and esp is not None else cexf if cexf is not None else ccf if ccf is not None else cf
    status = ("A" if result is not None and result >= 70 else
              "Pend." if cf is None or (cf < 70 and ccf is None) or (ccf is not None and ccf < 70 and cexf is None)
              else "R")
    return {"pcs": pcs, "cf": cf, "ccf": ccf, "cexf": cexf, "result": result, "status": status}


@grading_bp.route("/official/<int:assignment_id>", methods=["GET", "POST"])
@grades_access
def official_sheet(assignment_id):
    assignment = allowed_assignment(assignment_id)
    if assignment.course.kind != "academic":
        abort(404)
    # Formato por cuatro grupos de competencias para 3.º a 6.º.
    grade_name = assignment.section.grade.name.lower().strip()
    if not (grade_name[:1] in "3456" or grade_name.startswith(
            ("tercero", "tercer", "cuarto", "quinto", "sexto"))):
        abort(404)
    locked, correction_mode = grade_edit_policy(assignment)
    enrollments = (db.session.query(Enrollment)
                   .filter_by(section_id=assignment.section_id)
                   .order_by(Enrollment.numero_orden.is_(None), Enrollment.numero_orden, Enrollment.id).all())
    ids = [e.id for e in enrollments]
    existing_rows = (db.session.query(OfficialGrade)
                     .filter_by(assignment_id=assignment.id)
                     .filter(OfficialGrade.enrollment_id.in_(ids)).all()) if ids else []
    existing = {(r.enrollment_id, r.group_number, r.period_number, r.kind): r for r in existing_rows}
    fields = [(g, p, k) for g in range(1, 5) for p in range(1, 5) for k in ("P", "RP")]
    fields += [(0, 0, k) for k in ("CEC", "CEX", "ESP")]
    if request.method == "POST":
        changes = []
        for enrollment in enrollments:
            vals = {(g, p, k): existing[(enrollment.id, g, p, k)].score
                    for g, p, k in fields if (enrollment.id, g, p, k) in existing}
            updated_periods = set()
            for g, period, kind in fields:
                name = f"n_{enrollment.id}_{g}_{period}_{kind}"
                if name not in request.form:
                    continue
                if grade_column_code(period, kind) in locked and not correction_mode:
                    flash("El registro contiene una columna bloqueada. Revisa los permisos antes de guardar.", "warning")
                    return redirect(url_for("grading.official_sheet", assignment_id=assignment.id))
                raw = request.form[name].strip()
                old = existing.get((enrollment.id, g, period, kind))
                try:
                    score = Decimal(raw) if raw else None
                    if raw and (not raw.isascii() or not raw.isdigit() or not 0 <= score <= 100):
                        raise ValueError()
                except (InvalidOperation, ValueError):
                    flash(f"Nota inválida: {enrollment.student.user.full_name} ({kind}). Utiliza solo números enteros de 0 a 100.", "danger")
                    return redirect(url_for("grading.official_sheet", assignment_id=assignment.id))
                key = (g, period, kind)
                if score == vals.get(key):
                    continue
                if score is None:
                    vals.pop(key)
                else:
                    vals[key] = score
                changes.append((enrollment.id, g, period, kind, old, score))
                if period:
                    updated_periods.add((g, period))
            # Las validaciones usan los valores guardados de las columnas bloqueadas.
            for g, period in updated_periods:
                original = vals.get((g, period, "P"))
                if (g, period, "RP") in vals and (original is None or original >= 70):
                    flash("La recuperación pedagógica requiere una nota original inferior a 70.", "danger")
                    return redirect(url_for("grading.official_sheet", assignment_id=assignment.id))
            result = official_calculate(vals)
            if (0, 0, "CEC") in vals and (result["cf"] is None or result["cf"] >= 70):
                flash("La completiva solo corresponde a una CF inferior a 70.", "danger")
                return redirect(url_for("grading.official_sheet", assignment_id=assignment.id))
            if (0, 0, "CEX") in vals and (result["ccf"] is None or result["ccf"] >= 70):
                flash("La extraordinaria requiere una completiva no aprobada.", "danger")
                return redirect(url_for("grading.official_sheet", assignment_id=assignment.id))
            if (0, 0, "ESP") in vals and (result["cexf"] is None or result["cexf"] >= 70):
                flash("La evaluación especial requiere una extraordinaria no aprobada.", "danger")
                return redirect(url_for("grading.official_sheet", assignment_id=assignment.id))
        try:
            for eid, g, period, kind, old, score in changes:
                before = old.score if old else None
                if score is None:
                    db.session.delete(old)
                elif old is None:
                    db.session.add(OfficialGrade(enrollment_id=eid, assignment_id=assignment.id,
                                                group_number=g, period_number=period, kind=kind,
                                                score=score, updated_by_id=current_user.id))
                else:
                    old.score = score
                    old.updated_by_id = current_user.id
                db.session.add(OfficialGradeAudit(enrollment_id=eid, assignment_id=assignment.id,
                                                 group_number=g, period_number=period, kind=kind,
                                                 old_score=before, new_score=score, actor_id=current_user.id))
            db.session.commit()
            flash(f"Registro guardado: {len(changes)} cambio(s).", "success")
            return redirect(url_for("grading.official_sheet", assignment_id=assignment.id))
        except IntegrityError:
            db.session.rollback()
            flash("No se pudieron guardar las calificaciones.", "danger")
    rows = []
    for enrollment in enrollments:
        vals = {(g, p, k): existing[(enrollment.id, g, p, k)].score
                for g, p, k in fields if (enrollment.id, g, p, k) in existing}
        rows.append((enrollment, vals, official_calculate(vals)))
    # Avisar si existe información en la hoja genérica anterior, sin convertirla ni borrarla.
    legacy_sheet_exists = bool(db.session.query(GradeEntry.id).filter_by(
        assignment_id=assignment.id).first())
    return render_template("grading/official.html", assignment=assignment, rows=rows,
                           legacy_sheet_exists=legacy_sheet_exists, locked=locked,
                           correction_mode=correction_mode, has_locked_columns=bool(locked),
                           editable_columns=[label for code, label in GRADE_COLUMNS.items() if code not in locked])

@grading_bp.route("/reports")
@grades_access
def reports():
    q = db.session.query(Section).order_by(Section.year_id.desc(), Section.grade_id, Section.name)
    if current_user.role == "teacher":
        official_sections = teacher_official_section_ids()
        if not official_sections:
            abort(403)
        q = q.filter(Section.id.in_(official_sections))
    sections = q.all()
    section_id = request.args.get("section_id", type=int)
    period = request.args.get("period", 1, type=int)
    if period not in (1, 2, 3, 4):
        abort(400)
    selected = next((x for x in sections if x.id == section_id), None)
    if section_id is not None and selected is None:
        abort(403)
    teacher_is_official = (
        current_user.role == "teacher"
        and selected is not None
        and selected.id in teacher_official_section_ids()
    )
    return render_template(
        "grading/reports.html", sections=sections, selected=selected,
        period=period, teacher_is_official=teacher_is_official)

@grading_bp.route("/reports/section/<int:section_id>")
@grades_access
def report_section(section_id):
    section = db.get_or_404(Section, section_id)
    period = request.args.get("period", 1, type=int)
    if period not in (1, 2, 3, 4):
        abort(400)
    # Solo la persona vinculada como docente oficial de ESTA sección
    # tiene permiso de lectura de sus boletines. Una asignación de materia
    # no concede acceso al boletín por períodos.
    is_official = (
        current_user.role == "teacher"
        and section.id in teacher_official_section_ids()
    )
    if current_user.role == "teacher" and not is_official:
        abort(403)
    assignments = (db.session.query(TeachingAssignment)
                   .filter_by(section_id=section.id)
                   .order_by(TeachingAssignment.id).all())
    academic = [a for a in assignments if a.course.kind == "academic"]
    technical = [a for a in assignments if a.course.kind == "technical"]
    # Configuración específica para la asignación, sección y año escolar.
    tech_aids = [a.id for a in technical]
    all_ras = (db.session.query(TechnicalRA)
               .filter(TechnicalRA.assignment_id.in_(tech_aids))
               .order_by(TechnicalRA.number).all()) if tech_aids else []
    ras_by_assignment = {a.id: [] for a in technical}
    for ra in all_ras:
        ras_by_assignment[ra.assignment_id].append(ra)
    ra_columns = max([11] + [len(v) for v in ras_by_assignment.values()])
    enrollments = db.session.query(Enrollment).filter_by(section_id=section.id).order_by(Enrollment.numero_orden.is_(None), Enrollment.numero_orden, Enrollment.id).all()
    eids = [e.id for e in enrollments]
    aids = [a.id for a in academic]
    grades = (db.session.query(OfficialGrade).filter(
        OfficialGrade.enrollment_id.in_(eids),
        OfficialGrade.assignment_id.in_(aids),
        OfficialGrade.kind.in_(("P", "RP")),
        OfficialGrade.period_number <= period).all()) if eids and aids else []
    lookup = {(g.enrollment_id, g.assignment_id, g.group_number, g.period_number, g.kind): g.score for g in grades}
    ra_ids = [ra.id for ra in all_ras]
    ra_marks = (db.session.query(TechnicalRAMark)
                .filter(TechnicalRAMark.ra_id.in_(ra_ids),
                        TechnicalRAMark.enrollment_id.in_(eids)).all()) if ra_ids and eids else []
    marks_by_enrollment_ra = {}
    for mark in ra_marks:
        marks_by_enrollment_ra.setdefault((mark.enrollment_id, mark.ra_id), []).append(mark)
    sheets = []
    for enrollment in enrollments:
        courses = []
        for assignment in academic:
            groups = []
            for group in range(1, 5):
                values = []
                for p in range(1, 5):
                    if p > period:
                        values.append(None)
                        continue
                    original = lookup.get((enrollment.id, assignment.id, group, p, "P"))
                    recovery = lookup.get((enrollment.id, assignment.id, group, p, "RP"))
                    values.append(recovery if original is not None and original < 70 and recovery is not None else original)
                groups.append(values)
            courses.append({"name": assignment.course.name, "groups": groups})
        modules = []
        for assignment in technical:
            ras = ras_by_assignment[assignment.id]
            vals = {}
            for ra in ras:
                marks = marks_by_enrollment_ra.get((enrollment.id, ra.id), [])
                vals[ra.number] = ra_visible(ra, marks, upto_period=period)
            total, complete, status = technical_total(
                ras,
                {ra.id: marks_by_enrollment_ra.get((enrollment.id, ra.id), []) for ra in ras},
                upto_period=period)
            modules.append({
                "name": assignment.course.name, "values": vals,
                "total": (f"{total}/100" + ("" if complete else " (parcial)")) if total is not None else "",
                "status": status if ras else "RA sin configurar",
            })
        # ORDEN_FILAS_BOLETIN_TERCERO_V2
        # Ordenar las filas ya construidas, justo antes de enviarlas al boletín.
        # No cambia matrículas, calificaciones ni la tabla de registros docentes.
        if str(section.grade.name).strip().startswith("3"):
            courses.sort(key=lambda curso: (
                _clave_materia_tercero(curso["name"]),
                curso["name"].casefold(),
            ))
        ordenar_filas_boletin(section, courses, modules)  # ORDEN_BOLETINES_4_6_2026_2027
        sheets.append({"enrollment": enrollment, "courses": courses, "modules": modules})
    year_director = db.session.query(SchoolYearDirector).filter_by(year_id=section.year_id).first()
    section_homeroom = db.session.query(SectionHomeroomTeacher).filter_by(section_id=section.id).first()
    return render_template("grading/report_print.html", section=section, period=period,
                           sheets=sheets, ra_columns=ra_columns,
                           director_name=year_director.name if year_director else None,
                           homeroom_teacher_name=section_homeroom.teacher_name if section_homeroom else None,
                           limited=current_user.role == "teacher" and not is_official)
