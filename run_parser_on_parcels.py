import time
import subprocess
import sys

def main():
    try:
        with open('slu_parcels.txt', 'r') as f:
            parcels = f.read().splitlines()
    except FileNotFoundError:
        print("Error: slu_parcels.txt not found.")
        sys.exit(1)
        
    for parcel in parcels:
        parcel = parcel.strip()
        if not parcel:
            continue
            
        print(f"Processing parcel: {parcel}")
        subprocess.run(["python3", "erealproperty_parser.py", parcel, "--outdir", "./data"])
        
        # Wait for 3 seconds before processing the next parcel
        print("Waiting 3 seconds...")
        time.sleep(3)

if __name__ == '__main__':
    main()
