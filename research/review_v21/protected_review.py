"""Open a generated protected-lane assignment for its designated practice reviewer."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).absolute().parent))
if __name__=="__main__":
    try:
        from synthetic_fixtures import reviewer_demo
        reviewer_demo("protected")
    except (ValueError,OSError,KeyError,TypeError) as exc:
        sys.exit(str(exc))
