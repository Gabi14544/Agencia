import anthropic

from app.agent.prompts import ACTUALIZAR_LEAD_TOOL, SYSTEM_PROMPT
from app.config import settings

client = anthropic.Anthropic(api_key=settings.anthropic_api_key)


def get_response(
    conversation_history: list[dict],
) -> tuple[str, dict]:
    """
    Sends the conversation to Claude and returns:
    - reply_text: the assistant's message to send to the user
    - lead_updates: dict of lead fields extracted via tool_use (may be empty)
    """
    response = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=1024,
        system=SYSTEM_PROMPT,
        tools=[ACTUALIZAR_LEAD_TOOL],
        messages=conversation_history,
    )

    reply_text = ""
    lead_updates: dict = {}

    for block in response.content:
        if block.type == "text":
            reply_text = block.text
        elif block.type == "tool_use" and block.name == "actualizar_lead":
            lead_updates = {k: v for k, v in block.input.items() if v is not None}

    # If Claude only called the tool without a text response, ask it for one
    if not reply_text and lead_updates:
        follow_up_history = conversation_history + [
            {"role": "assistant", "content": response.content},
            {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": next(
                            b.id for b in response.content if b.type == "tool_use"
                        ),
                        "content": "ok",
                    }
                ],
            },
        ]
        follow_up = client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=1024,
            system=SYSTEM_PROMPT,
            tools=[ACTUALIZAR_LEAD_TOOL],
            messages=follow_up_history,
        )
        for block in follow_up.content:
            if block.type == "text":
                reply_text = block.text
                break

    return reply_text, lead_updates
