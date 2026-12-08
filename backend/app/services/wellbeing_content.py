"""Phase 8: fixed, reviewed wellbeing content (no generated text, no medical claims).

Help numbers (India):
- 112: national emergency number.
- Tele-MANAS 14416 or 1-800-891-4416: Government of India 24x7 mental health helpline (free).
- Elderline 14567: national helpline for senior citizens.
"""

from datetime import date

POSITIVE_MESSAGES = [
    "Every new day is a fresh start. Take it one gentle step at a time.",
    "You are cared for, and your family thinks of you often.",
    "A short walk, a cup of tea, a favourite song: small joys matter.",
    "It is okay to rest. Rest is part of taking care of yourself.",
    "Your stories and your wisdom are precious to the people around you.",
    "Take a slow breath. You have handled many days before this one.",
    "Sunlight, fresh air and a friendly voice can brighten any day.",
    "You do not have to do everything today. One small thing is enough.",
    "Someone is smiling today because of something you once did for them.",
    "Drinking a glass of water is a kind thing to do for yourself.",
    "Call someone you love today, even just to say hello.",
    "Be as kind to yourself as you have been to others.",
    "Feelings come and go like clouds. You are the sky.",
    "Notice three things around you that you like. Let them make you smile.",
    "Your health matters, and taking your medicines is a way of caring for yourself.",
    "Music you loved when you were young can still lift your heart today.",
    "It is brave to ask for help. Your care team is here for you.",
    "A good laugh is good medicine. Remember something funny from long ago.",
    "Plants, birds and the morning sky: nature is always there to enjoy.",
    "You are not alone. Your caretaker and family are only a call away.",
    "Today, be proud of something small you did well.",
    "Slow and steady is a fine way to go through the day.",
    "Share a memory with someone today. It is a gift to both of you.",
    "Gentle stretching in the morning can help the body feel lighter.",
    "Your voice and your company mean a lot to the people who love you.",
    "Whatever today brings, you have a care team standing with you.",
    "Write down one thing you are thankful for. It can be very small.",
    "Taking things one moment at a time is enough.",
]

# Supportive replies after a mood check-in (never clinical; they invite connection).
MOOD_REPLIES = {
    1: "Thank you for telling us. You are not alone. Would you like to talk to someone you trust, "
       "or try a slow breathing exercise together?",
    2: "Thank you for sharing. Some days are harder. A short rest, a slow breath or a call to someone "
       "close may help a little.",
    3: "Thank you. An okay day is still a day well lived. Maybe something small and pleasant today?",
    4: "Lovely to hear you are feeling good. Keep doing the things that help you.",
    5: "Wonderful! Your happiness brightens the day for everyone around you.",
}

MOOD_LABELS = {1: "Very low", 2: "Low", 3: "Okay", 4: "Good", 5: "Very good"}

BREATHING_EXERCISES = [
    {"id": "calm", "name": "Calm breathing", "description": "Breathe in slowly, hold a little, breathe out slowly.",
     "steps": [{"label": "Breathe in", "seconds": 4}, {"label": "Hold", "seconds": 2},
               {"label": "Breathe out", "seconds": 6}], "rounds": 5},
    {"id": "gentle", "name": "Gentle breathing", "description": "Simple slow breaths, no holding.",
     "steps": [{"label": "Breathe in", "seconds": 4}, {"label": "Breathe out", "seconds": 4}], "rounds": 6},
]

HELP_CONTACTS = [
    {"name": "Emergency", "number": "112", "note": "Police, ambulance, fire: any emergency in India"},
    {"name": "Tele-MANAS (mental health support)", "number": "14416",
     "note": "Free, 24 hours, Government of India. Also 1-800-891-4416"},
    {"name": "Elderline (senior citizens)", "number": "14567", "note": "National helpline for older people"},
]

DISCLAIMER = ("These check-ins help your care team stay in touch. They are not a medical test and "
              "do not give a diagnosis.")


def message_for(day: date, patient_key: str = "") -> str:
    """Same message all day for a patient; different patients see different ones."""
    seed = day.toordinal() + sum(ord(c) for c in patient_key)
    return POSITIVE_MESSAGES[seed % len(POSITIVE_MESSAGES)]
