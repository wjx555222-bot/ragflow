"""Optional local OCR in a bounded child process; never send documents to APIs."""
import importlib.util,json,os,subprocess,sys,tempfile
from pathlib import Path
from app.core.config import settings


def ocr_runtime():
    installed=all(importlib.util.find_spec(name) is not None for name in ('rapidocr_onnxruntime','pypdfium2','PIL'))
    return {'enabled':settings.pdf_ocr_enabled,'dependencies_installed':installed,
            'max_pages_per_document':settings.pdf_ocr_max_pages,'timeout_seconds':settings.pdf_ocr_timeout_seconds,
            'engine':'rapidocr_onnxruntime_local_cpu','scope':'recognition_not_verified_financial_or_layout_truth'}


def extract_pdf_ocr(file_path,pages):
    if not settings.pdf_ocr_enabled or not ocr_runtime()['dependencies_installed']:
        return {'status':'unavailable','pages':{}}
    selected=sorted(set(pages))[:settings.pdf_ocr_max_pages]
    if any(type(page) is not int or page<1 or page>200 for page in selected): raise ValueError('OCR页码无效')
    root=Path(__file__).resolve().parents[2]
    # The base interpreter avoids the Windows venv launcher leaving a child
    # behind on timeout. Explicit search paths preserve this environment's deps.
    bootstrap='import sys,json;sys.path[:0]=json.loads(sys.argv[1]);from app.services.ocr_worker import main;main(sys.argv[2:])'
    temporary=tempfile.TemporaryDirectory(prefix='ragflow-ocr-')
    try:
        output=Path(temporary.name)/'result.json'
        result=subprocess.run([getattr(sys,'_base_executable',sys.executable),'-c',bootstrap,
            json.dumps([str(root),*[p for p in sys.path if p]]),str(Path(file_path).resolve()),json.dumps(selected),str(output)],
            cwd=root,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
            timeout=settings.pdf_ocr_timeout_seconds,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        if result.returncode!=0 or not output.is_file() or output.stat().st_size>1000000:
            return {'status':'failed','pages':{}}
        value=json.loads(output.read_text(encoding='utf8'))
        if not isinstance(value,dict) or not isinstance(value.get('pages'),dict): return {'status':'failed','pages':{}}
        return value
    except (subprocess.TimeoutExpired,ValueError,OSError):
        return {'status':'failed_or_timed_out','pages':{}}
    finally:
        path=Path(temporary.name).resolve()
        if not path.is_relative_to(Path(tempfile.gettempdir()).resolve()) or not path.name.startswith('ragflow-ocr-'):
            raise RuntimeError('Unexpected OCR temporary directory')
        temporary.cleanup()
