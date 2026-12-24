from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    model_serializer,
    model_validator,
)


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)


Level = Annotated[float, Field(strict=True, ge=0, le=1)]
Seconds = Annotated[float, Field(strict=True, ge=0)]
Name = Annotated[str, Field(min_length=1, max_length=80)]


class Transform(Input):
    identity_strength: Level = 0.85
    expression_preservation: Level = 0.95
    skin_tone_blending: Level = 0.70
    facial_detail_enhancement: Level = 0.55
    motion_consistency: Level = 0.90
    edge_blending: Level = 0.75
    lighting_correction: StrictBool = True
    face_restoration: StrictBool = True
    flicker_reduction: StrictBool = True
    replacement_model: Literal["ghost_1_256", "simswap_unofficial_512"] = "ghost_1_256"
    quality_preset: Literal["fast", "balanced", "high"] = "balanced"
    restoration_strength: Level = 0.45
    occlusion_protection: Literal["standard", "enhanced"] = "enhanced"

    @model_serializer(mode="wrap")
    def serialize_settings(self, handler):
        # Keep the original v1 response shape for clients that omit these options.
        data = handler(self)
        for key in (
            "replacement_model",
            "quality_preset",
            "restoration_strength",
            "occlusion_protection",
        ):
            if key not in self.model_fields_set:
                data.pop(key, None)
        return data


class Output(Input):
    resolution: Literal["Original", "480p", "720p", "1080p", "4K"] = "Original"
    frame_rate: Literal["Original", "24 fps", "25 fps", "30 fps", "60 fps"] = "Original"
    format: Literal["MP4", "WebM", "MOV"] = "MP4"
    quality: Literal["High", "Standard", "Maximum"] = "High"
    aspect_ratio: Literal["Original", "16:9", "9:16", "1:1"] = "Original"
    preserve_audio: StrictBool = True
    ai_generated_label: StrictBool = True

    @model_validator(mode="after")
    def label(self):
        if not self.ai_generated_label:
            raise ValueError("AI disclosure is mandatory")
        return self


class Assignment(Input):
    detection_id: UUID | None = None
    face_index: Annotated[int, Field(strict=True, ge=0, le=31)] | None = None
    track_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,80}$")
    reference_id: UUID


class Project(Input):
    name: Name = "Untitled project"
    video_id: UUID | None = None
    assignments: list[Assignment] = Field(default_factory=list, max_length=32)
    settings: Transform = Field(default_factory=Transform)
    output: Output = Field(default_factory=Output)
    start: Seconds = 0
    end: Seconds | None = None
    consent: StrictBool = False

    @model_validator(mode="after")
    def relationships(self):
        if self.end is not None and self.end <= self.start:
            raise ValueError("Trim end must follow start")
        if not self.video_id and (self.assignments or self.start or self.end is not None):
            raise ValueError("Assignments and trim require a video")
        if len({a.track_id for a in self.assignments}) != len(self.assignments):
            raise ValueError("Duplicate face track")
        return self


class Patch(Input):
    name: Name | None = None
    video_id: UUID | None = None
    assignments: list[Assignment] | None = Field(None, max_length=32)
    settings: Transform | None = None
    output: Output | None = None
    start: Seconds | None = None
    end: Seconds | None = None
    consent: StrictBool | None = None

    @model_validator(mode="after")
    def check(self):
        if not self.model_fields_set or any(
            getattr(self, k) is None for k in self.model_fields_set - {"end", "video_id"}
        ):
            raise ValueError("Supply valid fields to update")
        return self


class Detection(Input):
    video_id: UUID
    consent: StrictBool
    start: Seconds = 0
    end: Seconds | None = None
    max_dim: Annotated[int, Field(strict=True, ge=320, le=1280)] = 640
    min_face: Annotated[int, Field(strict=True, ge=12, le=640)] = 16
    device: Literal["auto", "cpu", "cuda", "dml"] | None = None
    sample_fps: Annotated[float, Field(strict=True, gt=0, le=60)] | None = None
    score_threshold: Annotated[float, Field(strict=True, ge=0.3, le=0.95)] = 0.62


class ReferenceValidation(Input):
    face_index: Annotated[int, Field(strict=True, ge=0, le=31)] | None = None
    media_id: UUID
    consent: StrictBool


class JobRequest(Input):
    project_id: UUID
    consent: StrictBool
    detection_id: UUID | None = None
    settings: Transform | None = None
    device: Literal["auto", "dml", "cuda", "cpu"] | None = None
    reference_face_indices: dict[str, Annotated[int, Field(strict=True, ge=0, le=32)]] = Field(
        default_factory=dict
    )


class ExportOutput(Output):
    resolution: Literal["Original", "480p", "720p", "1080p"] = "Original"
    format: Literal["MP4"] = "MP4"
    frame_rate: Literal["Original"] = "Original"
    aspect_ratio: Literal["Original"] = "Original"


class ExportRequest(Input):
    job_id: UUID
    consent: StrictBool
    output: ExportOutput = Field(default_factory=ExportOutput)


class Cancel(Input):
    reason: str = Field(default="user_requested", min_length=1, max_length=200)
