from pathlib import Path
from xml.sax.saxutils import escape


def complaint_pdf(complaint, destination):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Image

    styles = getSampleStyleSheet()
    story = [Paragraph('ROADSCAN | Road defect complaint', styles['Title']),
             Paragraph(f"Reference: {escape(complaint['id'])}", styles['Normal']), Spacer(1, 14)]
    for line in complaint['text'].splitlines():
        story.append(Paragraph(escape(line), styles['BodyText']))
    for field in ('original_evidence_image', 'annotated_evidence_image'):
        filename = complaint['defect'].get(field)
        if filename:
            if not Path(filename).is_file():
                raise ValueError(f'Missing evidence attachment: {filename}')
            story.append(Paragraph(field.replace('_', ' ').title(), styles['Heading2']))
            picture = Image(filename)
            picture._restrictSize(470, 320)
            story.append(picture)
    SimpleDocTemplate(str(destination), pagesize=A4).build(story)
