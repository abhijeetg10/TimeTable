import os
import hashlib
import glob

def hash_file(filepath):
    if not os.path.exists(filepath):
        return "FILE_NOT_FOUND"
    h = hashlib.sha256()
    with open(filepath, 'rb') as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()

def hash_directory(dirpath):
    if not os.path.exists(dirpath):
        return "DIR_NOT_FOUND"
    hashes = {}
    for root, dirs, files in os.walk(dirpath):
        for f in sorted(files):
            fp = os.path.join(root, f)
            rel = os.path.relpath(fp, dirpath)
            hashes[rel] = hash_file(fp)
    return hashes

if __name__ == "__main__":
    import sys
    label = sys.argv[1] if len(sys.argv) > 1 else "STATE"
    print(f"=== HASH SNAPSHOT: {label} ===")
    db_hash = hash_file("backend/timetable.db")
    print(f"backend/timetable.db: {db_hash}")
    
    upload_hashes = hash_directory("backend/app/uploads")
    print(f"backend/app/uploads/ ({len(upload_hashes)} files):")
    for fname, fhash in upload_hashes.items():
        print(f"  {fname}: {fhash}")
