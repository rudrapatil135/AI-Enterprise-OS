
import pymupdf
from docx import Document as DocxDocument


def extract_text(file_path, file_type):

    file_type = file_type.upper()

    # Extract text from PDF
    if file_type == "PDF":

        extracted_text = ""

        with pymupdf.open(file_path) as pdf:
            for page_number, page in enumerate(pdf, start=1):
                page_text = page.get_text()

                extracted_text += (
                    f"\n--- Page {page_number} ---\n"
                    f"{page_text}"
                )

        return extracted_text.strip()

    # Extract text from DOCX
    elif file_type == "DOCX":

        doc = DocxDocument(file_path)

        paragraphs = [
            paragraph.text
            for paragraph in doc.paragraphs
            if paragraph.text.strip()
        ]

        return "\n".join(paragraphs)

    # Extract text from TXT
    elif file_type == "TXT":

        with open(file_path, "r", encoding="utf-8-sig") as file:
            return file.read()

    else:
        raise ValueError("Unsupported document format.")
