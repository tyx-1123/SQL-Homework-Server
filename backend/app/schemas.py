from typing import Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.alias_generators import to_camel

T = TypeVar("T")


class CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True)


class UserOut(CamelModel):
    platform_admin: bool = False
    teacher_approved: bool = True
    id: str
    name: str
    role: Literal["student", "teacher", "admin"]
    student_no: str | None = None
    class_name: str | None = None
    class_id: str | None = None


class ManagedUserOut(CamelModel):
    id: str
    account: str
    name: str
    role: Literal["student", "teacher", "admin"]
    teacher_approved: bool = True
    student_no: str | None = None
    class_id: str | None = None
    class_name: str = ""
    created_at: str


class ManagedUserCreate(CamelModel):
    account: str = Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")
    name: str = Field(min_length=1, max_length=64)
    role: Literal["student", "teacher"] = "student"
    student_no: str | None = Field(default=None, max_length=32)
    class_id: str | None = None
    password: str = Field(min_length=8, max_length=128)


class ManagedUserUpdate(CamelModel):
    account: str = Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")
    name: str = Field(min_length=1, max_length=64)
    role: Literal["student", "teacher", "admin"]
    student_no: str | None = Field(default=None, max_length=32)
    class_id: str | None = None
    password: str = ""


class LoginIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    account: str
    password: str


class LoginOut(CamelModel):
    token: str
    user: UserOut


class JoinClassIn(CamelModel):
    invite_code: str = Field(min_length=1, max_length=64)


class ClassOption(CamelModel):
    id: str
    name: str


class ClassSelectionIn(JoinClassIn):
    class_id: str | None = Field(default=None, min_length=1, max_length=36)


class RegisterIn(JoinClassIn):
    account: str = Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")
    name: str = Field(min_length=1, max_length=64)
    student_no: str = Field(min_length=1, max_length=32)
    password: str = Field(min_length=8, max_length=128)


class TeacherRegisterIn(CamelModel):
    account: str = Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")
    name: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=8, max_length=128)


class TeacherRegisterOut(CamelModel):
    message: str
    pending_approval: bool = True


class ClassCreate(CamelModel):
    name: str = Field(min_length=1, max_length=80)


class InviteOut(CamelModel):
    invite_code: str


class ExpectedResult(CamelModel):
    columns: list[str] = Field(min_length=1, max_length=100)
    rows: list[list[str | int | float | bool | None]] = Field(max_length=100)


class Weights(BaseModel):
    sql_audit: int = Field(10, ge=0, le=100)
    requirement: int = Field(30, ge=0, le=100)
    execution: int = Field(20, ge=0, le=100)
    image_match: int = Field(30, ge=0, le=100)
    quality: int = Field(10, ge=0, le=100)

    @model_validator(mode="after")
    def validate_total(self):
        if sum(self.model_dump().values()) != 100:
            raise ValueError("评分项合计应为 100")
        return self


class GradingConfig(BaseModel):
    weights: Weights = Field(default_factory=Weights)
    fixtures: list[str] = Field(default_factory=list, max_length=5)
    topic: str = Field(default="", max_length=60)


class AssignmentIn(CamelModel):
    grading_config: GradingConfig | None = None
    title: str
    requirement: str = ""
    reference_image: str | None = None
    expected_result: ExpectedResult | None = None
    reference_sql: str | None = Field(default=None, max_length=80000)
    ignore_row_order: bool = False
    init_sql: str | None = None
    class_id: str
    deadline: str | None = None
    status: Literal["open", "closed"] = "open"


class AssignmentOut(CamelModel):
    grading_config: GradingConfig | None = None
    id: str
    title: str
    requirement: str
    reference_image: str | None = None
    expected_result: ExpectedResult | None = None
    reference_sql: str | None = None
    has_reference_sql: bool = False
    has_expected_result: bool = False
    ignore_row_order: bool = False
    init_sql: str | None = None
    class_id: str
    class_name: str
    deadline: str | None = None
    status: Literal["open", "closed"]
    submitted: bool = False
    my_status: str | None = None
    submission_count: int = 0
    pass_rate: float = 0.0
    created_at: str


class StageOut(CamelModel):
    stage: str
    ok: bool
    report: str
    deducted: int = 0
    archived_feedback: bool = False


class SubmissionIn(CamelModel):
    assignment_id: str
    sql_text: str = Field(min_length=1, max_length=80000)
    request_id: str | None = Field(default=None, min_length=8, max_length=64)
    file_name: str | None = None


class SubmissionOut(CamelModel):
    published: bool
    submission_count: int | None = None
    task_id: str | None = None
    id: str
    assignment_id: str
    assignment_title: str
    student_id: str
    student_name: str
    student_no: str
    class_name: str
    sql_text: str
    submitted_at: str
    status: str
    score: float | None = None
    stages: list[StageOut] = []
    teacher_comment: str | None = None
    ai_raw: object | None = None
    file_name: str | None = None


class ReviewIn(CamelModel):
    score: float = Field(ge=0, le=100)
    comment: str = ""
    status: Literal["passed", "needs_review", "failed_sql", "failed_requirement",
                    "failed_execution", "failed_image"] | None = None


class QueryResultOut(CamelModel):
    columns: list[str]
    rows: list[list[object]]
    cost_ms: int | None = None
    truncated: bool = False


class ExecuteOut(CamelModel):
    ok: bool
    message: str | None = None
    error_line: int | None = None
    result: QueryResultOut | None = None
    explain: str | None = None
    schema_tables: list["SchemaTableOut"] | None = Field(default=None, alias="schema")


class SchemaColumnOut(CamelModel):
    name: str
    type: str
    key: str | None = None


class SchemaTableOut(CamelModel):
    name: str
    columns: list[SchemaColumnOut]


class SandboxSessionOut(CamelModel):
    session_id: str
    database: str
    schema_tables: list[SchemaTableOut] = Field(serialization_alias="schema", validation_alias="schema")


class SandboxExecuteIn(CamelModel):
    sql: str


class GradingTaskIn(CamelModel):
    submission_id: str


class GradingTaskOut(CamelModel):
    progress: str | None = None
    ahead: int | None = None
    submission_status: str | None = None
    task_id: str
    submission_id: str
    status: str
    stages: list[StageOut] = []
    score: float | None = None
    error: str | None = None
    outputs: dict[str, object] | None = None


class ExportIn(CamelModel):
    scope: Literal["assignment", "class", "term", "period", "project"]
    content: Literal["grades", "originals", "reports", "both"] = "grades"
    ids: list[str] = []
    format: Literal["xlsx", "csv", "zip"] = "xlsx"


class ExportOut(CamelModel):
    job_id: str
    scope: str
    content: str
    format: str
    status: str
    progress: int
    file_url: str | None = None
    created_at: str


class TrendPoint(CamelModel):
    date: str
    submitted: int
    passed: int


class DistributionItem(CamelModel):
    range: str
    count: int


class ErrorItem(CamelModel):
    type: str
    count: int


class AssignmentRate(CamelModel):
    title: str
    pass_rate: float


class DashboardOut(CamelModel):
    pending_reviews: int
    grading_errors: int
    pass_rate: float
    total_submissions: int
    today_submissions: int
    trend: list[TrendPoint]
    score_distribution: list[DistributionItem]
    top_errors: list[ErrorItem]
    assignment_pass_rate: list[AssignmentRate]


class ManagedClass(ClassOption):
    teacher_id: str | None
    student_count: int


class ClassOut(CamelModel):
    teacher_id: str | None = None
    expires_at: str | None = None
    id: str
    name: str
    student_count: int
    assignment_count: int
    pass_rate: float
    invite_code: str | None = None


class StudentOut(CamelModel):
    submission_count: int
    id: str
    name: str
    student_no: str
    total_score: float


class SettingsOut(CamelModel):
    pass_score: int
    max_submissions_per_day: int
    sandbox_timeout_ms: int
    sandbox_row_limit: int
    model_name: str


class SettingsIn(CamelModel):
    pass_score: int = Field(ge=60, le=100)
    max_submissions_per_day: int = Field(ge=1, le=100)
    sandbox_timeout_ms: int = Field(ge=500, le=60000)
    sandbox_row_limit: int = Field(ge=10, le=1000)
    model_name: str = ""


class PageOut(CamelModel, Generic[T]):
    list: list[T]
    total: int
    page: int
    page_size: int
