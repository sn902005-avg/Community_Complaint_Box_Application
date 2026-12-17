from services.ai_service import analyze_complaint

complaint = """
There is a large pothole near the school entrance.
Several vehicles are struggling to pass, and it may cause accidents.
"""

result = analyze_complaint(complaint)

print("\n--- AI COMPLAINT ANALYSIS ---\n")
print(result)