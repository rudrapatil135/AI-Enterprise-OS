
import os

from google import genai

from django.shortcuts import render, get_object_or_404
from django.http import JsonResponse
from django.views.decorators.http import require_POST, require_GET
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator

from .models import Document, DocumentAnalysis
from .document_processor import extract_text


# Display upload webpage
@login_required(login_url="login")
def upload_page(request):
    return render(request, "document_agent/upload.html")


# Create Gemini client
def get_gemini_client():
    api_key = os.getenv("GEMINI_API_KEY")

    if not api_key:
        raise ValueError("Gemini API key is not configured.")

    return genai.Client(api_key=api_key)


# Generate AI response using document content
def generate_ai_response(extracted_text, instruction):

    client = get_gemini_client()

    prompt = f"""
You are an intelligent and professional AI Document Intelligence Assistant.

Use ONLY the information available in the provided document.

CORE INSTRUCTIONS:
1. Follow the user's instruction carefully and answer using only the document content.
2. Automatically select the most suitable response format. Never ask the user to choose a format.
3. Use a short, direct paragraph for simple questions and explanations.
4. For summaries, provide a brief overview followed by meaningful headings and concise bullet points.
5. For key-point extraction, use clear, concise, single-level bullet points wherever possible.
6. For requirements and objectives, group related information under meaningful headings.
7. Avoid unnecessary nested bullet points. Prefer a single-level list for related items.
8. Use Markdown headings with consistent hierarchy. Use ## for main sections and ### for subsections.
9. Never place headings inside bullet points. Headings must start on a separate line.
10. Do not generate incomplete, misspelled, empty, or repetitive headings.
11. Use Markdown tables for dates, deadlines, schedules, structured records, and meaningful comparisons.
12. For important dates, use columns such as Date, Event, and Description whenever the information is available.
13. Never convert ordinary lists, requirements, or simple explanations into tables unnecessarily.
14. For document questions, answer directly first. Use headings, bullets, or tables only when they improve clarity.
15. Respect any explicit format requested by the user.
16. Avoid repeating information across sections.
17. Keep all responses professional, concise, well-organized, and easy to read.

ACCURACY:
- Do not invent information.
- Do not assume missing facts.
- If information is unavailable in the document, clearly mention that.
- Use only the document content as the factual source.

USER INSTRUCTION:
{instruction}

DOCUMENT CONTENT:
{extracted_text[:30000]}
"""

    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt
    )

    if not response.text:
        raise ValueError("Gemini did not return a response.")

    return response.text.strip()


# Save generated AI analysis in database
def save_document_analysis(document, analysis_type, response, instruction=""):

    return DocumentAnalysis.objects.create(
        document=document,
        analysis_type=analysis_type,
        instruction=instruction,
        response=response
    )




# Upload and extract document text
@login_required(login_url="login")
@require_POST
def upload_document(request):

    uploaded_file = request.FILES.get("file")

    if not uploaded_file:
        return JsonResponse(
            {"error": "Please select a document."},
            status=400
        )

    max_size = 10 * 1024 * 1024

    if uploaded_file.size > max_size:
        return JsonResponse(
            {"error": "File size must not exceed 10 MB."},
            status=400
        )

    validator = FileExtensionValidator(
        allowed_extensions=["pdf", "docx", "txt"]
    )

    try:
        validator(uploaded_file)
    except ValidationError:
        return JsonResponse(
            {"error": "Only PDF, DOCX and TXT files are allowed."},
            status=400
        )

    file_type = uploaded_file.name.rsplit(".", 1)[-1].upper()

    document = Document.objects.create(
        owner=request.user,
        title=uploaded_file.name,
        file=uploaded_file,
        file_type=file_type
    )

    try:
        extracted_text = extract_text(
            document.file.path,
            document.file_type
        )

        document.extracted_text = extracted_text
        document.save(update_fields=["extracted_text"])

    except Exception:
        document.file.delete(save=False)
        document.delete()

        return JsonResponse(
            {
                "error": (
                    "Document could not be processed. "
                    "Please check the file and try again."
                )
            },
            status=400
        )

    if not extracted_text.strip():
        return JsonResponse({
            "message": (
                "Document uploaded, but no readable text was found. "
                "Scanned PDFs may require OCR."
            ),
            "document_id": document.id,
            "title": document.title,
            "file_type": document.file_type,
            "extracted_text_characters": 0,
            "extracted_text_preview": "",
            "summary": ""
        }, status=201)

    return JsonResponse({
        "message": "Document uploaded and text extracted successfully.",
        "document_id": document.id,
        "title": document.title,
        "file_type": document.file_type,
        "extracted_text_characters": len(extracted_text),
        "extracted_text_preview": extracted_text[:500],
        "summary": ""
    }, status=201)


# Generate summary on user request
@login_required(login_url="login")
@require_POST
def generate_document_summary(request):

    document_id = request.POST.get("document_id")

    document = get_object_or_404(
        Document,
        id=document_id,
        owner=request.user
    )

    if not document.extracted_text.strip():
        return JsonResponse(
            {"error": "No readable text is available."},
            status=400
        )

    try:
        summary = generate_ai_response(
            document.extracted_text,
            "Generate a clear and concise summary. "
            "Include the main purpose and important information."
        )

        document.summary = summary
        document.save(update_fields=["summary"])

        save_document_analysis(
            document,
            "SUMMARY",
            summary,
            "Generate a clear and concise summary."
        )

        return JsonResponse({
            "message": "Summary generated successfully.",
            "summary": summary
        })

    except Exception:
        return JsonResponse(
            {"error": "Unable to generate summary. Please try again."},
            status=502
        )


# Extract important key points
@login_required(login_url="login")
@require_POST
def extract_key_points(request):

    document_id = request.POST.get("document_id")

    document = get_object_or_404(
        Document,
        id=document_id,
        owner=request.user
    )

    if not document.extracted_text.strip():
        return JsonResponse(
            {"error": "No readable text is available."},
            status=400
        )

    try:
        result = generate_ai_response(
            document.extracted_text,
            "Extract the most important key points from the document. "
            "Present them as clear bullet points."
        )

        save_document_analysis(
            document,
            "KEY_POINTS",
            result,
            "Extract the most important key points."
        )

        return JsonResponse({
            "message": "Key points extracted successfully.",
            "result": result
        })

    except Exception:
        return JsonResponse(
            {"error": "Unable to extract key points. Please try again."},
            status=502
        )


# Extract important dates
@login_required(login_url="login")
@require_POST
def extract_important_dates(request):

    document_id = request.POST.get("document_id")

    document = get_object_or_404(
        Document,
        id=document_id,
        owner=request.user
    )

    if not document.extracted_text.strip():
        return JsonResponse(
            {"error": "No readable text is available."},
            status=400
        )

    try:
        result = generate_ai_response(
            document.extracted_text,
            "Extract all important dates, deadlines, events and "
            "their descriptions. If no dates are found, say so."
        )

        save_document_analysis(
            document,
            "IMPORTANT_DATES",
            result,
            "Extract all important dates, deadlines, events and descriptions."
        )

        return JsonResponse({
            "message": "Important dates extracted successfully.",
            "result": result
        })

    except Exception:
        return JsonResponse(
            {"error": "Unable to extract important dates. Please try again."},
            status=502
        )


# Custom document analysis
@login_required(login_url="login")
@require_POST
def custom_document_analysis(request):

    document_id = request.POST.get("document_id")
    instruction = request.POST.get("instruction", "").strip()

    if not instruction:
        return JsonResponse(
            {"error": "Please enter your instructions."},
            status=400
        )

    if len(instruction) > 1000:
        return JsonResponse(
            {"error": "Instructions must not exceed 1000 characters."},
            status=400
        )

    document = get_object_or_404(
        Document,
        id=document_id,
        owner=request.user
    )

    if not document.extracted_text.strip():
        return JsonResponse(
            {"error": "No readable text is available."},
            status=400
        )

    try:
        result = generate_ai_response(
            document.extracted_text,
            instruction
        )

        save_document_analysis(
            document,
            "CUSTOM_ANALYSIS",
            result,
            instruction
        )

        return JsonResponse({
            "message": "Document analysis completed successfully.",
            "result": result
        })

    except Exception:
        return JsonResponse(
            {"error": "Unable to analyze document. Please try again."},
            status=502
        )


# Answer questions using document content
@login_required(login_url="login")
@require_POST
def ask_document_question(request):

    document_id = request.POST.get("document_id")
    question = request.POST.get("question", "").strip()

    if not document_id:
        return JsonResponse(
            {"error": "Document ID is required."},
            status=400
        )

    if not question:
        return JsonResponse(
            {"error": "Please enter a question."},
            status=400
        )

    if len(question) > 1000:
        return JsonResponse(
            {"error": "Question must not exceed 1000 characters."},
            status=400
        )

    try:
        document = Document.objects.get(
            id=document_id,
            owner=request.user
        )
    except (Document.DoesNotExist, ValueError, TypeError):
        return JsonResponse(
            {"error": "Document not found."},
            status=404
        )

    if not document.extracted_text.strip():
        return JsonResponse(
            {"error": "No readable text is available."},
            status=400
        )

    try:
        answer = generate_ai_response(
            document.extracted_text,
            "Answer this user question clearly and accurately:\n"
            + question
        )

        save_document_analysis(
            document,
            "ASK_AI",
            answer,
            question
        )

        return JsonResponse({
            "message": "Answer generated successfully.",
            "document_id": document.id,
            "question": question,
            "answer": answer
        })

    except Exception:
        return JsonResponse(
            {"error": "Unable to generate an answer. Please try again."},
            status=502
        )


# Display current user's document history
@login_required(login_url="login")
@require_GET
def document_history(request):

    documents = Document.objects.filter(
        owner=request.user
    ).order_by("-uploaded_at")

    document_list = []

    for document in documents:
        document_list.append({
            "id": document.id,
            "title": document.title,
            "file_type": document.file_type,
            "uploaded_at": document.uploaded_at.isoformat()
        })

    return JsonResponse({
        "documents": document_list
    })


# Display details of a selected document
@login_required(login_url="login")
@require_GET
def document_detail(request, document_id):

    document = get_object_or_404(
        Document,
        id=document_id,
        owner=request.user
    )

    return JsonResponse({
        "id": document.id,
        "title": document.title,
        "file_type": document.file_type,
        "uploaded_at": document.uploaded_at.isoformat(),
        "summary": document.summary,
        "extracted_text": document.extracted_text,
        "analyses": [
            {
                "id": analysis.id,
                "analysis_type": analysis.analysis_type,
                "instruction": analysis.instruction,
                "response": analysis.response,
                "created_at": analysis.created_at.isoformat()
            }
            for analysis in document.analyses.order_by("created_at")
        ]
    })


# Delete a document belonging to the current user
@login_required(login_url="login")
@require_POST
def delete_document(request, document_id):

    try:
        document = Document.objects.get(
            id=document_id,
            owner=request.user
        )
    except (Document.DoesNotExist, ValueError, TypeError):
        return JsonResponse(
            {"error": "Document not found."},
            status=404
        )

    document.file.delete(save=False)
    document.delete()

    return JsonResponse({
        "message": "Document deleted successfully."
    })
