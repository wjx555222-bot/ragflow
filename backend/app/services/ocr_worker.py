"""No app/database imports: CPU OCR worker with page/pixel/text limits."""
import json,math
from pathlib import Path


def main(args):
    import numpy as np
    import pypdfium2 as pdfium
    from rapidocr_onnxruntime import RapidOCR
    filename,raw_pages,output=args
    pages=json.loads(raw_pages)
    if not isinstance(pages,list) or len(pages)>20: raise ValueError('OCR page limit')
    engine=RapidOCR(intra_op_num_threads=1,inter_op_num_threads=1)
    document=pdfium.PdfDocument(filename)
    results={};total=0
    try:
        if len(document)>200: raise ValueError('PDF page limit')
        for number in pages:
            if type(number) is not int or not 1<=number<=len(document): raise ValueError('Invalid page')
            page=document[number-1]
            bitmap=None;image=None
            try:
                width,height=page.get_size()
                if not all(math.isfinite(value) and value>0 for value in (width,height)): raise ValueError('Invalid dimensions')
                scale=min(2,math.sqrt(4000000/(width*height)))
                bitmap=page.render(scale=scale)
                image=bitmap.to_pil().convert('RGB')
                rows,_=engine(np.asarray(image))
                texts=[];scores=[];truncated=False
                for _,text,score in (rows or [])[:1000]:
                    if not isinstance(text,str) or not math.isfinite(float(score)): continue
                    if len(text)>2000 or total+len(text)>100000:
                        truncated=True;break
                    texts.append(text);scores.append(float(score));total+=len(text)
                results[str(number)]={'text':'\n'.join(texts),
                    'minimum_confidence':round(min(scores),4) if scores else None,'truncated':truncated,'manual_review_required':True}
            finally:
                if image is not None: image.close()
                if bitmap is not None: bitmap.close()
                page.close()
    finally: document.close()
    Path(output).write_text(json.dumps({'status':'completed','pages':results},ensure_ascii=False),encoding='utf8')
