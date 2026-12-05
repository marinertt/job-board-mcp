"""Job-board adapter output model."""

from pydantic import BaseModel, ConfigDict


class JobHit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    company: str
    title: str
    location: str
    url: str
    source_id: str
    description: str = ""
    posting_date: str = "Unknown"
    posting_date_note: str = ""
    work_arrangement: str = "Unknown"
    source_job_id: str = ""
    application_url: str = ""
    deadline: str = ""
