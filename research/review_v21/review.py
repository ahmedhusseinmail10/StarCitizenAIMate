"""Development and practice reviewer entry. Protected assignments have a separate entry."""
import argparse
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).absolute().parent))
import assignments
import desk


def main(role="development"):
    ap=argparse.ArgumentParser(description=f"{role} reviewer desk")
    sub=ap.add_subparsers(dest="cmd",required=True)
    if role=="development":
        sub.add_parser("list")
        p=sub.add_parser("review")
        p.add_argument("frame_id")
        p.add_argument("reviewer")
    p=sub.add_parser("assigned")
    p.add_argument("assignment_sha256")
    p.add_argument("reviewer")
    p.add_argument("slot",type=int)
    args=ap.parse_args()
    if args.cmd=="list":
        for row in desk.catalog().values():
            print(row["id"],row["task"],row["split"])
        return
    row=(desk.builtin(args.frame_id) if args.cmd=="review" else
         assignments.assigned(args.assignment_sha256,args.reviewer,role,args.slot))
    from screen import launch
    launch(desk.answer_ledger(args.reviewer,role),row,args.reviewer)


if __name__=="__main__":
    try:
        from synthetic_fixtures import session
        with session():
            main()
    except (ValueError,OSError,KeyError,TypeError) as exc:
        sys.exit(str(exc))
