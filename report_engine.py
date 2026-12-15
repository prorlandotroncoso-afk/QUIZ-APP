"""Individual PDF and optional SMTP delivery; no AI calls or persistent files."""
import os
import ssl
import smtplib
from email.message import EmailMessage
from email.utils import parseaddr
from io import BytesIO
from xml.sax.saxutils import escape


def build_pdf(result, answers):
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, KeepTogether, Flowable
    from reportlab.graphics.shapes import Drawing, Circle, Wedge, String
    purple = colors.HexColor('#6343D9')
    ink = colors.HexColor('#172038')
    green = colors.HexColor('#15803D')
    red = colors.HexColor('#B91C1C')
    amber = colors.HexColor('#A16207')
    styles = getSampleStyleSheet()
    normal = ParagraphStyle('QG', parent=styles['BodyText'], fontName='Helvetica', fontSize=10, leading=15, textColor=ink, spaceAfter=4, splitLongWords=True)
    def p(value, style=normal):
        return Paragraph(escape(str(value)).replace('\n','<br/>'), style)
    heading = ParagraphStyle('QGHeading', parent=normal, fontName='Helvetica-Bold', fontSize=22, leading=27)
    small = ParagraphStyle('QGSmall', parent=normal, fontSize=9, leading=13, textColor=colors.HexColor('#64748B'))
    bold = ParagraphStyle('QGBold', parent=normal, fontName='Helvetica-Bold')
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=42, rightMargin=42, topMargin=55, bottomMargin=47, title='QuizGenix - Informe individual')
    def page(c, d):
        w,h = A4
        c.setFillColor(purple); c.roundRect(42,h-39,22,22,5,fill=1,stroke=0)
        c.setFillColor(colors.white); c.setFont('Helvetica-Bold',14); c.drawCentredString(53,h-33,'Q')
        c.setFillColor(ink); c.setFont('Helvetica-Bold',15); c.drawString(72,h-32,'QuizGenix.')
        c.setStrokeColor(colors.HexColor('#E2E8F0')); c.line(42,h-46,w-42,h-46); c.line(42,35,w-42,35)
        c.setFillColor(colors.HexColor('#64748B')); c.setFont('Helvetica',8); c.drawString(42,23,'quizgenix.com | Informe individual de evaluación'); c.drawRightString(w-42,23,f'Página {d.page}')
    story = [p('INFORME INDIVIDUAL DE EVALUACIÓN',small),p(result['Modelo'],heading),p(result['Marca'],small),Spacer(1,8)]
    rows = [[p(label,small),p(result[key])] for label,key in [('Participante','Nombre'),('Correo','Email'),('Equipo','Equipo'),('Fecha','Fecha')]]
    table=Table(rows,colWidths=[100,411]); table.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'TOP'),('LINEBELOW',(0,0),(-1,-1),0.4,colors.HexColor('#E2E8F0'))]));story += [table,Spacer(1,13)]
    score,total=result['Puntaje'],result['Total']; blanks=sum(a['estado']=='blanco' for a in answers); wrong=total-score-blanks
    chart=Drawing(132,120); angle=90
    for n,col in [(score,green),(wrong,red),(blanks,amber)]:
        if n and total:
            end=angle+360*n/total; chart.add(Wedge(66,60,49,angle,end,fillColor=col,strokeColor=None));angle=end
    chart.add(Circle(66,60,34,fillColor=colors.white,strokeColor=None)); chart.add(String(66,55,result['Porcentaje'],fontName='Helvetica-Bold',fontSize=16,textAnchor='middle',fillColor=ink))
    summary=Table([[chart,[p(f'{score} de {total} correctas',heading),p(f'{wrong} incorrectas | {blanks} sin responder'),p('Resultado de la evaluación',small)]]],colWidths=[145,366]);summary.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,-1),colors.HexColor('#F5F3FF')),('VALIGN',(0,0),(-1,-1),'MIDDLE'),('TOPPADDING',(0,0),(-1,-1),10),('BOTTOMPADDING',(0,0),(-1,-1),10)]));story += [summary,Spacer(1,15),p('Detalle de la evaluación',heading)]
    for i,a in enumerate(answers,1):
        col,bg,label={'correcta':(green,'#F0FDF4','CORRECTA'),'incorrecta':(red,'#FFF1F1','INCORRECTA'),'blanco':(amber,'#FFFBEB','SIN RESPONDER')}[a['estado']]
        status=ParagraphStyle('Status',parent=small,textColor=col,fontName='Helvetica-Bold')
        # Keep short question cards together; allow very long paragraphs to split normally.
        parts=[p(f'PREGUNTA {i} · {label}',status),p(a['pregunta'],bold),p('Tu respuesta: '+(a['respuesta'] or 'Sin responder')),p('Respuesta correcta: '+a['correcta']),Spacer(1,9)]
        if sum(len(str(a[k] or '')) for k in ('pregunta','respuesta','correcta')) < 1100:
            card=Table([[parts]],colWidths=[511]);card.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,-1),colors.HexColor(bg)),('BOX',(0,0),(-1,-1),0.4,col),('LEFTPADDING',(0,0),(-1,-1),10),('RIGHTPADDING',(0,0),(-1,-1),10),('TOPPADDING',(0,0),(-1,-1),8),('BOTTOMPADDING',(0,0),(-1,-1),4)]));story += [card,Spacer(1,8)]
        else: story += parts
    doc.build(story,onFirstPage=page,onLaterPages=page)
    return buf.getvalue()


def send_report(result, pdf):
    """Return False when explicitly unconfigured. Raise on transport errors."""
    host=os.environ.get('QUIZGENIX_SMTP_HOST','').strip()
    if not host: return False
    sender=os.environ['QUIZGENIX_SMTP_FROM']
    recipient=result['Email'].strip()
    if '\r' in recipient or '\n' in recipient or parseaddr(recipient)[1]!=recipient or '@' not in recipient or ',' in recipient or ';' in recipient:
        raise ValueError('Dirección de correo inválida')
    mode=os.environ.get('QUIZGENIX_SMTP_MODE','starttls').lower()
    if mode not in ('starttls','ssl'): raise ValueError('SMTP requiere TLS')
    port=int(os.environ.get('QUIZGENIX_SMTP_PORT','465' if mode=='ssl' else '587'))
    msg=EmailMessage(); msg['From']=sender; msg['To']=recipient; msg['Subject']='QuizGenix | Informe de evaluación'
    msg.set_content(f"Hola, {result['Nombre']}:\n\nCompletaste la evaluación {result['Modelo']}.\nResultado: {result['Puntaje']}/{result['Total']} ({result['Porcentaje']}).\nAdjuntamos el informe completo en PDF.\n\nQuizGenix\nhttps://quizgenix.com")
    msg.add_attachment(pdf,maintype='application',subtype='pdf',filename='QuizGenix-informe.pdf')
    ctx=ssl.create_default_context()
    connection=smtplib.SMTP_SSL(host,port,timeout=8,context=ctx) if mode=='ssl' else smtplib.SMTP(host,port,timeout=8)
    with connection as smtp:
        if mode=='starttls': smtp.ehlo();smtp.starttls(context=ctx);smtp.ehlo()
        user=os.environ.get('QUIZGENIX_SMTP_USER','')
        if user: smtp.login(user,os.environ['QUIZGENIX_SMTP_PASSWORD'])
        smtp.send_message(msg)
    return True
