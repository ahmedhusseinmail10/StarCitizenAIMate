import argparse, csv, hashlib, json, shutil
from pathlib import Path
import cv2

FILES = {
 'lower': 'Squadron 42 - Star Citizen 2026.12.22 - 00.27.19.01.mp4',
 'upper': 'Squadron 42 - Star Citizen 2026.12.22 - 00.32.02.02.mp4',
}

def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()

def extract(source, target, rate=2):
    target.mkdir(parents=True, exist_ok=False)
    cap = cv2.VideoCapture(str(source))
    rows = []
    try:
        fps = cap.get(cv2.CAP_PROP_FPS)
        expected = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        if not cap.isOpened() or not 0 < fps < 1000 or not 0 < rate <= fps:
            raise ValueError('Invalid video or sampling rate')
        i = 0
        next_sample = 0.0
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            if i / fps >= next_sample:
                name = f'{i:08d}.jpg'
                if not cv2.imwrite(str(target / name), frame, [cv2.IMWRITE_JPEG_QUALITY, 95]):
                    raise OSError('Image write failed')
                rows.append((name, i, round(i/fps, 6), frame.shape[1], frame.shape[0]))
                next_sample += 1/rate
            i += 1
        if not rows or (expected > 0 and i < expected - 1):
            raise RuntimeError(f'Incomplete decoding: {i}/{expected}')
        return rows, fps, i
    finally:
        cap.release()

def main():
    p = argparse.ArgumentParser()
    p.add_argument('--source', type=Path, required=True)
    p.add_argument('--workspace', type=Path, required=True)
    args = p.parse_args()
    dest = args.workspace / 'Datasets' / 'Perseus-Dataset-001'
    archive = args.workspace / 'Recordings' / 'LIVE-5.0.0-13468618' / 'RSI-Perseus' / 'Dataset-001'
    if dest.exists() or archive.exists():
        raise SystemExit('Output already exists; inspect it before retrying. No overwrite.')
    sources = {k: args.source / v for k,v in FILES.items()}
    if not all(f.is_file() for f in sources.values()):
        raise SystemExit('Expected recordings missing')
    required = sum(f.stat().st_size for f in sources.values()) + 40*1024**3
    if shutil.disk_usage(args.workspace).free < required:
        raise SystemExit('Insufficient free space (source sizes plus 40 GiB reserve required)')
    dest.mkdir(parents=True)
    archive.mkdir(parents=True)
    metadata = {'dataset':'AIM-DS-PERSEUS-001','build':'13468618','channel':'LIVE','ship':'RSI Perseus','status':'incomplete','sampling_fps':2,'recordings':[]}
    manifest = dest / 'metadata.json'
    manifest.write_text(json.dumps(metadata, indent=2))
    with (dest/'frames.csv').open('w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        writer.writerow(['recording','image','frame_index','estimated_seconds','width','height','label'])
        for key, source in sources.items():
            print('Processing', key, flush=True)
            copy = archive / source.name
            sha = digest(source)
            shutil.copy2(source, copy)
            if digest(copy) != sha:
                raise RuntimeError('Copy hash mismatch')
            rows, fps, count = extract(copy, dest/'frames'/key)
            writer.writerows((key, f'frames/{key}/{name}', i,t,w,h,'') for name,i,t,w,h in rows)
            metadata['recordings'].append({'recording':key,'filename':source.name,'sha256':sha,'fps':fps,'decoded_frames':count,'extracted_images':len(rows),'user_reported_station':key})
            print(f'{key}: {count} decoded, {len(rows)} extracted', flush=True)
    metadata['status']='extracted_unlabeled'
    manifest.write_text(json.dumps(metadata, indent=2))
    print('Dataset:', dest)

if __name__ == '__main__':
    main()
