"""
/api/scenarios  —  describe available call scenarios and their required fields
"""

from fastapi import APIRouter
from models.schemas import ScenarioInfo, ScenarioType, ScenariosResponse

router = APIRouter(prefix="/scenarios", tags=["Scenarios"])


SCENARIOS: list[ScenarioInfo] = [
    ScenarioInfo(
        type=ScenarioType.APPOINTMENT_REMINDER,
        name="Appointment Reminder & Confirmation",
        description=(
            "An AI agent (Sarah) calls the patient to remind them of an upcoming "
            "appointment and collects a confirmation, cancellation, or reschedule request."
        ),
        required_fields=[
            "patient_name",
            "appointment_date",
            "appointment_time",
            "doctor_name",
        ],
        example_payload={
            "phone_number": "+14155552671",
            "scenario_type": "appointment_reminder",
            "appointment_details": {
                "patient_name": "Jane Doe",
                "appointment_date": "Wednesday, June 4th, 2025",
                "appointment_time": "10:30 AM",
                "doctor_name": "Dr. Sarah Johnson",
                "clinic_name": "HealthFirst Medical Center",
                "appointment_type": "Annual Physical",
                "clinic_address": "123 Health Street, Suite 200",
                "clinic_phone": "(555) 123-4567",
                "prep_instructions": "Please fast for 8 hours before your appointment.",
            },
        },
    )
]


@router.get(
    "",
    response_model=ScenariosResponse,
    summary="List available call scenarios",
)
async def list_scenarios() -> ScenariosResponse:
    return ScenariosResponse(scenarios=SCENARIOS)


@router.get(
    "/{scenario_type}",
    response_model=ScenarioInfo,
    summary="Get a specific scenario",
)
async def get_scenario(scenario_type: ScenarioType) -> ScenarioInfo:
    for s in SCENARIOS:
        if s.type == scenario_type:
            return s
    from fastapi import HTTPException
    raise HTTPException(status_code=404, detail=f"Scenario '{scenario_type}' not found")
