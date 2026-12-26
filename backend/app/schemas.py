from pydantic import BaseModel, Field

class ItemCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    category: str = Field(min_length=2, max_length=40)
    color: str = Field(min_length=2, max_length=40)
    style: str = "minimal"
    occasions: list[str] = []
    wear_count: int = Field(default=0, ge=0, le=1000)
    image_url: str | None = None

class Candidate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    category: str = "top"
    color: str = "neutral"
    style: str = "minimal"
    occasions: list[str] = ["casual", "office"]
    expected_wears: int = Field(default=8, ge=0, le=365)
    image_url: str | None = None

class OutfitSave(BaseModel):
    name: str
    item_ids: list[int]
    occasion: str = "casual"
    score: int = 0

class AskRequest(BaseModel):
    question: str = Field(min_length=2, max_length=500)

class AuthRegister(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    display_name: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=12, max_length=128)

class AuthLogin(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=128)

class LessonCompletion(BaseModel):
    answer_index: int = Field(ge=0, le=10)
    confidence: int = Field(ge=1, le=5)

class AssessmentResponse(BaseModel):
    question_id: str = Field(min_length=1, max_length=80)
    answer_index: int = Field(ge=0, le=10)
    confidence: int = Field(ge=1, le=5)
    rationale: str = Field(default="", max_length=500)

class AssessmentSubmission(BaseModel):
    responses: list[AssessmentResponse] = Field(min_length=1, max_length=20)

class TutorAsk(BaseModel):
    question: str = Field(min_length=2, max_length=500)

class LabColorRequest(BaseModel):
    first: str = Field(min_length=2, max_length=30)
    second: str = Field(min_length=2, max_length=30)

class LabFabricRequest(BaseModel):
    first: str = Field(min_length=2, max_length=30)
    second: str = Field(min_length=2, max_length=30)

class LabOutfitRequest(BaseModel):
    item_ids: list[int] = Field(min_length=1, max_length=8)

class ChallengeSubmissionInput(BaseModel):
    option_index: int | None = Field(default=None, ge=0, le=10)
    item_ids: list[int] = Field(default_factory=list, max_length=8)
    rationale: str = Field(default="", max_length=500)
