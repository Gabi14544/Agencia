from app.models.lead import Lead


def score_lead(lead: Lead) -> tuple[int, str]:
    """
    Calculate lead score (1-10) and category (hot/warm/cold).

    Scoring breakdown (max 10 points):
      Budget defined      → +2
      Location defined    → +2
      Timeline:
        immediate         → +3
        1-3months         → +2
        3-6months         → +1
        6months+          → +0
      Pre-approved (buyers only):
        True              → +3
        False             → +1
        None              → +0
    """
    points = 0

    if lead.budget_min or lead.budget_max:
        points += 2

    if lead.location:
        points += 2

    timeline_points = {
        "immediate": 3,
        "1-3months": 2,
        "3-6months": 1,
        "6months+": 0,
    }
    points += timeline_points.get(lead.timeline or "", 0)

    if lead.intent == "buy":
        if lead.pre_approved is True:
            points += 3
        elif lead.pre_approved is False:
            points += 1

    score = max(1, min(10, points))

    if score >= 8:
        category = "hot"
    elif score >= 5:
        category = "warm"
    else:
        category = "cold"

    return score, category


def is_qualification_complete(lead: Lead) -> bool:
    """Returns True when enough data has been collected to score the lead.
    Buyers also need pre_approved answered (True or False, not None).
    Location is optional — a lead without zone preference is still scoreable."""
    required_fields = [lead.intent, lead.timeline]
    has_budget = lead.budget_min is not None or lead.budget_max is not None
    if not (all(required_fields) and has_budget):
        return False
    # Buyers must have answered the pre-approval question
    if lead.intent == "buy" and lead.pre_approved is None:
        return False
    return True
