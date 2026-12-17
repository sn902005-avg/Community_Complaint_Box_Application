import os

from dotenv import load_dotenv
from google import genai

load_dotenv()

API_KEY = os.getenv("GEMINI_API_KEY")

client = genai.Client(api_key=API_KEY) if API_KEY else None


def analyze_complaint(description, context=None):

    if not client:
        return "Gemini API key not configured."

    context_text = context or "No additional complaint context provided."

    prompt = f"""
    Analyze the following civic complaint for an administrator.

    CURRENT COMPLAINT:
    {description}

    ADDITIONAL COMPLAINT CONTEXT:
    {context_text}

    Provide the following:

    1. Recommended department.
    2. Suggested urgency: High, Medium or Low.
    3. Short complaint summary.
    4. Related complaint patterns, if any.
    5. Administrative recommendation.

    Consider the supplied complaint context carefully.

    Repeated complaints and community votes may indicate
    that a problem affects multiple residents.

    Do not claim that complaints are duplicates unless
    the supplied information supports that conclusion.

    Do not automatically change complaint priority,
    department or status.

    This is an advisory analysis for an administrator.
    """

    try:

        response = client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=prompt
        )

        return response.text

    except Exception as e:

        return f"AI analysis failed: {str(e)}"