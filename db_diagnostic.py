# db_diagnostic.py
import os
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from dotenv import load_dotenv
import pymysql
from google.cloud.sql.connector import Connector, IPTypes

load_dotenv()

def run_db_diagnostic():
    print("🔍 [Diagnostic] Starting TV Guide Database Audit...\n" + "="*60)
    
    connection_name = os.getenv("GCP_SQL_CONNECTION_NAME")
    db_user = os.getenv("GCP_SQL_USER")
    db_pass = os.getenv("GCP_SQL_PASSWORD")
    db_name = os.getenv("GCP_SQL_DB", "epg_db")
    
    # 1. Print current system clocks
    ist_tz = ZoneInfo("Asia/Calcutta")
    now_ist = datetime.now(ist_tz)
    now_utc = datetime.now(timezone.utc)
    
    print("⏰ System Clocks:")
    print(f"  • Current IST: {now_ist.isoformat()}")
    print(f"  • Current UTC: {now_utc.isoformat()}")
    print("-" * 60)

    # 2. Connect to Cloud SQL MySQL
    try:
        print("🔌 Connecting to Google Cloud SQL...")
        connector = Connector()
        conn = connector.connect(
            connection_name,
            "pymysql",
            user=db_user,
            password=db_pass,
            db=db_name,
            enable_iam_auth=False,
            ip_type=IPTypes.PUBLIC
        )
        print("✅ Secure Connection Established!")
    except Exception as e:
        print(f"❌ Connection Failed: {e}")
        return

    try:
        with conn.cursor() as cur:
            # Audit A: Total records
            cur.execute("SELECT COUNT(*) FROM programs;")
            prog_count = cur.fetchone()[0]
            print(f"\n📊 Database Audit:")
            print(f"  • Total Programs Stored: {prog_count}")
            
            if prog_count == 0:
                print("🚨 Database is completely empty! Please run your sync pipeline: './sync_live_epg.py'")
                return
                
            # Audit B: Distinct airdates
            cur.execute("SELECT DISTINCT airdate FROM programs LIMIT 10;")
            dates = [row[0] for row in cur.fetchall()]
            print(f"  • Synced Dates Available in DB: {dates}")

            # Audit C: Inspect actual table timestamps
            cur.execute("SELECT title, start_time, end_time, channel_name FROM programs LIMIT 3;")
            rows = cur.fetchall()
            print("\n📋 Sample Database Records (First 3 rows):")
            for row in rows:
                print(f"  • Title: {row[0]} on {row[3]}")
                print(f"    - DB Start Time String: '{row[1]}'")
                print(f"    - DB End Time String:   '{row[2]}'")
                
            # Audit D: Check overlap simulation
            print("\n🔬 Simulating current-time overlap match:")
            sim_utc = now_utc.strftime("%Y-%m-%dT%H:%M:%S+00:00")
            print(f"  • Querying where start_time <= '{sim_utc}' AND end_time >= '{sim_utc}'")
            
            cur.execute("""
                SELECT COUNT(*) FROM programs 
                WHERE start_time <= %s AND end_time >= %s;
            """, (sim_utc, sim_utc))
            overlap_count = cur.fetchone()[0]
            print(f"  • Matching Shows Airing Live Right Now: {overlap_count}")
            
            if overlap_count == 0:
                # Find the nearest show start time
                cur.execute("SELECT MIN(start_time), MAX(end_time) FROM programs;")
                min_start, max_end = cur.fetchone()
                print(f"  • Schedule Range in DB: From '{min_start}' to '{max_end}'")
                print("  💡 Conclusion: The current machine clock is outside the schedule window stored in your DB!")
                print("     To fix this, run your sync pipeline to fetch today's fresh live listings.")

    except Exception as e:
        print(f"❌ SQL Execution Error: {e}")
    finally:
        conn.close()
        connector.close()
        print("\n" + "="*60 + "\nDiagnostic complete!")

if __name__ == "__main__":
    run_db_diagnostic()
