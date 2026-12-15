"""Policy for new 5BMath subscription periods; does not migrate old grants."""

from calendar import monthrange
from datetime import datetime

DIFFICULTIES = ('Nhận biết', 'Cơ bản', 'Vận dụng', 'Nâng cao', 'Tư duy')
QUESTION_ADVANCED = 'question_advanced'
QUESTION_THINKING = 'question_thinking'
EXAM_GENERAL = 'exam_general'
EXAM_SCHOOL = 'exam_school'
MASCOT = 'mascot'

MONTHLY = {
    'VIP': {QUESTION_ADVANCED: 100, QUESTION_THINKING: 0,
            EXAM_GENERAL: 4, EXAM_SCHOOL: 0, MASCOT: 0},
    'VIP+': {QUESTION_ADVANCED: 100, QUESTION_THINKING: 10,
             EXAM_GENERAL: 4, EXAM_SCHOOL: 4, MASCOT: 0},
}

PACKS = {
    'advanced-100': (QUESTION_ADVANCED, 100, 50000),
    'thinking-10': (QUESTION_THINKING, 10, 50000),
    'general-exams-10': (EXAM_GENERAL, 10, 50000),
    'school-exams-5': (EXAM_SCHOOL, 5, 50000),
}


def add_months(anchor, count):
    """Calculate from the original anchor, avoiding end-of-month drift."""
    if not isinstance(anchor, datetime) or type(count) is not int or count < 0:
        raise ValueError('Invalid cycle anchor or month offset')
    year, month = divmod(anchor.year * 12 + anchor.month - 1 + count, 12)
    month += 1
    return anchor.replace(year=year, month=month,
                          day=min(anchor.day, monthrange(year, month)[1]))


def cycle_at(start, end, instant):
    """Return the half-open monthly period containing instant, if active."""
    if not all(isinstance(value, datetime) and value.tzinfo is not None
               and value.utcoffset() is not None for value in (start, end, instant)):
        raise ValueError('Timezone-aware dates are required')
    if end <= start:
        raise ValueError('Invalid subscription period')
    if not start <= instant < end:
        return None
    local_instant = instant.astimezone(start.tzinfo)
    offset = max(0, (local_instant.year - start.year) * 12
                 + local_instant.month - start.month)
    if add_months(start, offset) > instant:
        offset -= 1
    cycle_start = add_months(start, offset)
    return offset, cycle_start, min(add_months(start, offset + 1), end)


def quota_for(tier, kind):
    if tier not in MONTHLY or kind not in MONTHLY[tier]:
        raise ValueError('Unknown tier or entitlement')
    return MONTHLY[tier][kind]


def eligible(tier, kind):
    return quota_for(tier, kind) > 0
