from datetime import datetime, timezone
from flask_login import UserMixin
from app import db

ROLES = ("admin", "staff", "teacher", "student", "psychologist", "coordinator", "liaison", "director", "academic_secretary", "guardian")
READ_ONLY_ROLES = ("psychologist", "coordinator", "liaison")
ADMINISTRATIVE_ROLES = ("admin", "staff", "director", "academic_secretary")


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False, index=True)
    email = db.Column(db.String(254), unique=True, nullable=False, index=True)
    full_name = db.Column(db.String(160), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="student")
    password_hash = db.Column(db.String(255), nullable=False)
    enabled = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=lambda: datetime.now(timezone.utc))
    last_login_at = db.Column(db.DateTime(timezone=True))

    @property
    def is_active(self):
        return self.enabled

    def get_id(self):
        return str(self.id)

class SchoolYear(db.Model):
    __tablename__ = "school_years"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(20), nullable=False, unique=True)


class GradeColumnLock(db.Model):
    __tablename__ = "grade_column_locks"
    id = db.Column(db.Integer, primary_key=True)
    year_id = db.Column(db.Integer, db.ForeignKey("school_years.id", ondelete="CASCADE"), nullable=False)
    column_code = db.Column(db.String(3), nullable=False)
    __table_args__ = (
        db.UniqueConstraint("year_id", "column_code", name="uq_grade_column_lock_year_code"),
        db.CheckConstraint(
            "column_code IN ('P1','RP1','P2','RP2','P3','RP3','P4','RP4','CEC','CEX','ESP')",
            name="valid_grade_column_lock_code",
        ),
    )


class Grade(db.Model):
    __tablename__ = "grades"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(60), nullable=False, unique=True)

class Section(db.Model):
    __tablename__ = "sections"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(60), nullable=False)
    year_id = db.Column(db.Integer, db.ForeignKey("school_years.id"), nullable=False)
    grade_id = db.Column(db.Integer, db.ForeignKey("grades.id"), nullable=False)
    year = db.relationship("SchoolYear")
    grade = db.relationship("Grade")
    __table_args__ = (db.UniqueConstraint("name", "year_id", "grade_id"),)
    @property
    def display_name(self):
        return f"{self.grade.name} - {self.name} ({self.year.name})"

class SchoolYearDirector(db.Model):
    """Nombre del director congelado para los boletines de un año escolar."""
    __tablename__ = "school_year_directors"
    id = db.Column(db.Integer, primary_key=True)
    year_id = db.Column(db.Integer, db.ForeignKey("school_years.id"), nullable=False, unique=True)
    name = db.Column(db.String(160), nullable=False)
    year = db.relationship("SchoolYear")


class SectionHomeroomTeacher(db.Model):
    """Docente encargado de una sección; se guarda su nombre al asignarlo."""
    __tablename__ = "section_homeroom_teachers"
    id = db.Column(db.Integer, primary_key=True)
    section_id = db.Column(db.Integer, db.ForeignKey("sections.id"), nullable=False, unique=True)
    teacher_id = db.Column(db.Integer, db.ForeignKey("teacher_profiles.id"), nullable=False)
    teacher_name = db.Column(db.String(160), nullable=False)
    section = db.relationship("Section")
    teacher = db.relationship("TeacherProfile")


class Course(db.Model):
    __tablename__ = "courses"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(150), nullable=False)
    code = db.Column(db.String(30), nullable=False, unique=True)
    kind = db.Column(db.String(20), nullable=False)
    __table_args__ = (db.CheckConstraint("kind IN ('academic', 'technical')"),)

class StudentProfile(db.Model):
    __tablename__ = "student_profiles"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, unique=True)
    code = db.Column(db.String(40), nullable=False, unique=True)
    user = db.relationship("User")

class GuardianStudentLink(db.Model):
    """Autorización explícita: la cuenta del tutor puede consultar esta ficha."""
    __tablename__ = "guardian_student_links"
    id = db.Column(db.Integer, primary_key=True)
    guardian_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    student_id = db.Column(db.Integer, db.ForeignKey("student_profiles.id"), nullable=False, index=True)
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=lambda: datetime.now(timezone.utc))
    guardian = db.relationship("User", foreign_keys=[guardian_id])
    student = db.relationship("StudentProfile")
    __table_args__ = (
        db.UniqueConstraint("guardian_id", "student_id", name="uq_guardian_student_link"),
    )


class TeacherProfile(db.Model):
    __tablename__ = "teacher_profiles"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, unique=True)
    code = db.Column(db.String(40), nullable=False, unique=True)
    user = db.relationship("User")

class Enrollment(db.Model):
    __tablename__ = "enrollments"
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey("student_profiles.id"), nullable=False)
    section_id = db.Column(db.Integer, db.ForeignKey("sections.id"), nullable=False)
    numero_orden = db.Column(db.Integer, nullable=True)
    student = db.relationship("StudentProfile")
    section = db.relationship("Section")
    __table_args__ = (
        db.UniqueConstraint("student_id", "section_id"),
        db.UniqueConstraint("section_id", "numero_orden", name="uq_enrollment_section_order"),
        db.CheckConstraint("numero_orden IS NULL OR numero_orden > 0", name="ck_enrollment_order_positive"),
    )

class TeachingAssignment(db.Model):
    __tablename__ = "teaching_assignments"
    id = db.Column(db.Integer, primary_key=True)
    teacher_id = db.Column(db.Integer, db.ForeignKey("teacher_profiles.id"), nullable=False)
    section_id = db.Column(db.Integer, db.ForeignKey("sections.id"), nullable=False)
    course_id = db.Column(db.Integer, db.ForeignKey("courses.id"), nullable=False)
    teacher = db.relationship("TeacherProfile")
    section = db.relationship("Section")
    course = db.relationship("Course")
    __table_args__ = (db.UniqueConstraint("teacher_id", "section_id", "course_id"),)

class PersonDetails(db.Model):
    """Información adicional: tabla separada para preservar esquemas anteriores."""
    __tablename__ = "person_details"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, unique=True)
    photo_filename = db.Column(db.String(100))
    document = db.Column(db.String(50))
    birth_date = db.Column(db.Date)
    nationality = db.Column(db.String(80))
    address = db.Column(db.String(250))
    phone = db.Column(db.String(40))
    occupation = db.Column(db.String(120))
    notes = db.Column(db.Text)
    specialty = db.Column(db.String(120))
    qualification = db.Column(db.String(120))
    hire_date = db.Column(db.Date)
    entry_date = db.Column(db.Date)
    guardian1_name = db.Column(db.String(160))
    guardian1_relationship = db.Column(db.String(80))
    guardian1_phone = db.Column(db.String(40))
    guardian2_name = db.Column(db.String(160))
    guardian2_relationship = db.Column(db.String(80))
    guardian2_phone = db.Column(db.String(40))
    user = db.relationship("User")


class EvaluationComponent(db.Model):
    """Período académico o RA, asociado a una asignatura/módulo."""
    __tablename__ = "evaluation_components"
    id = db.Column(db.Integer, primary_key=True)
    course_id = db.Column(db.Integer, db.ForeignKey("courses.id"), nullable=False)
    name = db.Column(db.String(80), nullable=False)
    weight = db.Column(db.Integer, nullable=False, default=100)
    position = db.Column(db.Integer, nullable=False, default=1)
    course = db.relationship("Course")
    __table_args__ = (
        db.UniqueConstraint("course_id", "name"),
        db.CheckConstraint("weight >= 0 AND weight <= 100", name="valid_component_weight"),
    )


class GradeEntry(db.Model):
    __tablename__ = "grade_entries"
    id = db.Column(db.Integer, primary_key=True)
    enrollment_id = db.Column(db.Integer, db.ForeignKey("enrollments.id"), nullable=False)
    assignment_id = db.Column(db.Integer, db.ForeignKey("teaching_assignments.id"), nullable=False)
    component_id = db.Column(db.Integer, db.ForeignKey("evaluation_components.id"), nullable=False)
    score = db.Column(db.Numeric(5, 2), nullable=False)
    updated_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=lambda: datetime.now(timezone.utc),
                           onupdate=lambda: datetime.now(timezone.utc))
    enrollment = db.relationship("Enrollment")
    assignment = db.relationship("TeachingAssignment")
    component = db.relationship("EvaluationComponent")
    __table_args__ = (
        db.UniqueConstraint("enrollment_id", "assignment_id", "component_id"),
        db.CheckConstraint("score >= 0 AND score <= 100", name="valid_grade_score"),
    )


class GradeAudit(db.Model):
    __tablename__ = "grade_audit"
    id = db.Column(db.Integer, primary_key=True)
    entry_id = db.Column(db.Integer, nullable=True)
    enrollment_id = db.Column(db.Integer, db.ForeignKey("enrollments.id"), nullable=False)
    assignment_id = db.Column(db.Integer, db.ForeignKey("teaching_assignments.id"), nullable=False)
    component_id = db.Column(db.Integer, db.ForeignKey("evaluation_components.id"), nullable=False)
    old_score = db.Column(db.Numeric(5, 2))
    new_score = db.Column(db.Numeric(5, 2))
    actor_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    changed_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=lambda: datetime.now(timezone.utc))


class OfficialGrade(db.Model):
    """Casillas del registro MINERD de 3.º: cuatro grupos, cuatro períodos y recuperaciones."""
    __tablename__ = "official_grades"
    id = db.Column(db.Integer, primary_key=True)
    enrollment_id = db.Column(db.Integer, db.ForeignKey("enrollments.id"), nullable=False)
    assignment_id = db.Column(db.Integer, db.ForeignKey("teaching_assignments.id"), nullable=False)
    group_number = db.Column(db.Integer, nullable=False)  # 1..4; 0 para evaluaciones finales
    period_number = db.Column(db.Integer, nullable=False)  # 1..4; 0 para evaluaciones finales
    kind = db.Column(db.String(20), nullable=False)  # P, RP, CEC, CEX, ESP
    score = db.Column(db.Numeric(5, 2), nullable=False)
    updated_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=lambda: datetime.now(timezone.utc),
                           onupdate=lambda: datetime.now(timezone.utc))
    __table_args__ = (
        db.UniqueConstraint("enrollment_id", "assignment_id", "group_number", "period_number", "kind"),
        db.CheckConstraint("score >= 0 AND score <= 100", name="official_score_range"),
        db.CheckConstraint("(kind IN ('P','RP') AND group_number BETWEEN 1 AND 4 AND period_number BETWEEN 1 AND 4) OR (kind IN ('CEC','CEX','ESP') AND group_number = 0 AND period_number = 0)", name="official_grade_key"),
    )


class OfficialGradeAudit(db.Model):
    """Historial de cambios de casillas del registro oficial."""
    __tablename__ = "official_grade_audit"
    id = db.Column(db.Integer, primary_key=True)
    enrollment_id = db.Column(db.Integer, db.ForeignKey("enrollments.id"), nullable=False)
    assignment_id = db.Column(db.Integer, db.ForeignKey("teaching_assignments.id"), nullable=False)
    group_number = db.Column(db.Integer, nullable=False)
    period_number = db.Column(db.Integer, nullable=False)
    kind = db.Column(db.String(20), nullable=False)
    old_score = db.Column(db.Numeric(5, 2))
    new_score = db.Column(db.Numeric(5, 2))
    actor_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    changed_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=lambda: datetime.now(timezone.utc))



class TechnicalRA(db.Model):
    """Ponderación de un RA para una asignación y sección concreta (no global al curso)."""
    __tablename__ = "technical_ra"
    id = db.Column(db.Integer, primary_key=True)
    assignment_id = db.Column(db.Integer, db.ForeignKey("teaching_assignments.id"), nullable=False)
    number = db.Column(db.Integer, nullable=False)
    maximum = db.Column(db.Integer, nullable=False)
    assignment = db.relationship("TeachingAssignment")
    __table_args__ = (
        db.UniqueConstraint("assignment_id", "number", name="uq_technical_ra_assignment_number"),
        db.CheckConstraint("number BETWEEN 1 AND 15", name="valid_ra_number"),
        db.CheckConstraint("maximum BETWEEN 1 AND 100", name="valid_ra_maximum"),
    )


class TechnicalRAMark(db.Model):
    """Nota y período de cada oportunidad. is_nc conserva los registros históricos sin nota."""
    __tablename__ = "technical_ra_marks"
    id = db.Column(db.Integer, primary_key=True)
    ra_id = db.Column(db.Integer, db.ForeignKey("technical_ra.id"), nullable=False)
    enrollment_id = db.Column(db.Integer, db.ForeignKey("enrollments.id"), nullable=False)
    attempt = db.Column(db.Integer, nullable=False)
    period_number = db.Column(db.Integer, nullable=False)
    score = db.Column(db.Integer)
    is_nc = db.Column(db.Boolean, nullable=False, default=False)
    updated_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=lambda: datetime.now(timezone.utc),
                           onupdate=lambda: datetime.now(timezone.utc))
    __table_args__ = (
        db.UniqueConstraint("ra_id", "enrollment_id", "attempt", name="uq_ra_enrollment_attempt"),
        db.CheckConstraint("attempt BETWEEN 1 AND 4", name="valid_ra_attempt"),
        db.CheckConstraint("period_number BETWEEN 1 AND 4", name="valid_ra_period"),
        db.CheckConstraint("(score IS NULL AND is_nc IS TRUE) OR (score BETWEEN 0 AND 100 AND is_nc IS FALSE)",
                           name="valid_ra_mark"),
    )


class TechnicalRAMarkAudit(db.Model):
    """Bitácora inmutable de cambios en las oportunidades de RA."""
    __tablename__ = "technical_ra_mark_audit"
    id = db.Column(db.Integer, primary_key=True)
    ra_id = db.Column(db.Integer, db.ForeignKey("technical_ra.id"), nullable=False)
    enrollment_id = db.Column(db.Integer, db.ForeignKey("enrollments.id"), nullable=False)
    attempt = db.Column(db.Integer, nullable=False)
    old_value = db.Column(db.String(8))
    new_value = db.Column(db.String(8))
    old_period = db.Column(db.Integer)
    new_period = db.Column(db.Integer)
    actor_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    changed_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=lambda: datetime.now(timezone.utc))


class ChangeLog(db.Model):
    """Registro administrativo de cambios no relacionados con notas.

    Las notas se conservan en sus tres tablas de auditoría especializadas.
    No se almacenan contraseñas, tokens ni contenido sensible de fichas.
    """
    __tablename__ = "change_logs"
    id = db.Column(db.Integer, primary_key=True)
    actor_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    action = db.Column(db.String(20), nullable=False)
    entity = db.Column(db.String(80), nullable=False)
    record_id = db.Column(db.Integer)
    summary = db.Column(db.Text, nullable=False)
    changed_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=lambda: datetime.now(timezone.utc), index=True)
    actor = db.relationship("User", foreign_keys=[actor_id])
