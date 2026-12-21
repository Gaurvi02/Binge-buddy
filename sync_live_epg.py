#!/usr/bin/env python3
"""
Automated Real-Time EPG Data Sync Pipeline
==========================================
Role: Senior Data Engineer
Source: TVmaze Live Broadcast Schedule API (api.tvmaze.com)
Target: Google Cloud SQL Database (epg_db)

Pipeline Flow:
1. Load environment configurations (.env)
2. Connect to Google Cloud SQL instance via Cloud SQL Connector
3. Initialize / migrate EPG tables (channels, programs)
4. Fetch today's real-time television broadcast schedule from TVmaze
5. Clean, transform, and normalize program listings
6. Ingest records into Cloud SQL
7. Audit and report total active channels and programs imported
"""

import os
import sys
import re
import json
import urllib.request
from datetime import datetime, timedelta, timezone
from dotenv import load_dotenv
import pymysql
from google.cloud.sql.connector import Connector, IPTypes

# Load environment configuration
load_dotenv()

# Sanitize GOOGLE_APPLICATION_CREDENTIALS if pointing to non-existent local file
adc_path = os.getenv("GOOGLE_APPLICATION_CREDENTIALS")
if adc_path and not os.path.exists(adc_path):
    os.environ.pop("GOOGLE_APPLICATION_CREDENTIALS", None)

def clean_html(raw_html: str) -> str:
    """Strip HTML tags and excess whitespace from summary strings."""
    if not raw_html:
        return "No description available."
    clean_text = re.sub(r'<[^>]+>', '', raw_html)
    return " ".join(clean_text.split())

def fetch_tvmaze_schedule(date_str: str = None) -> list:
    """Fetch live TV schedule from TVmaze API."""
    url = "https://api.tvmaze.com/schedule"
    if date_str:
        url += f"?date={date_str}"
    
    print(f"[TVmaze Pipeline] Fetching live broadcast listings from {url}...")
    headers = {
        "User-Agent": "TVGuide-EPG-Sync/1.0 (Google Cloud Data Engineering)"
    }
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=15) as response:
        if response.status != 200:
            raise RuntimeError(f"TVmaze API returned HTTP status {response.status}")
        data = json.loads(response.read().decode("utf-8"))
    
    print(f"[TVmaze Pipeline] Successfully fetched {len(data)} raw broadcast events.")
    return data

def get_db_connection(connector: Connector):
    """Establish connection to Cloud SQL MySQL instance."""
    connection_name = os.getenv("GCP_SQL_CONNECTION_NAME", "PROJECT_ID:asia-south1:tv-guide-project")
    user = os.getenv("GCP_SQL_USER", "epg_user")
    password = os.getenv("GCP_SQL_PASSWORD", "Password")
    db_name = os.getenv("GCP_SQL_DB", "epg_db")

    print(f"[Database] Connecting to Cloud SQL instance: {connection_name} (User: {user}, DB: {db_name})...")
    conn = connector.connect(
        connection_name,
        "pymysql",
        user=user,
        password=password,
        db=db_name,
        enable_iam_auth=False,
        ip_type=IPTypes.PUBLIC
    )
    return conn

def init_schema(cursor):
    """Create or verify channels and programs tables."""
    print("[Database] Initializing relational schema (channels, programs)...")
    
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS channels (
            id INT AUTO_INCREMENT PRIMARY KEY,
            name VARCHAR(255) NOT NULL UNIQUE,
            country VARCHAR(100) DEFAULT 'US',
            timezone VARCHAR(100) DEFAULT 'America/New_York',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS programs (
            id INT AUTO_INCREMENT PRIMARY KEY,
            channel_id INT,
            channel_name VARCHAR(255) NOT NULL,
            title VARCHAR(255) NOT NULL,
            episode_name VARCHAR(255),
            genres VARCHAR(255),
            start_time VARCHAR(64) NOT NULL,
            end_time VARCHAR(64) NOT NULL,
            description TEXT,
            language VARCHAR(50) DEFAULT 'English',
            runtime INT DEFAULT 30,
            airdate VARCHAR(32),
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (channel_id) REFERENCES channels(id) ON DELETE CASCADE,
            INDEX idx_channel_time (channel_name, start_time),
            INDEX idx_genres (genres)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
    """)

def sync_epg_data():
    """Main synchronization pipeline function."""
    print("=" * 70)
    print(" REAL-TIME EPG DATA SYNC PIPELINE (TVmaze -> Cloud SQL)")
    print("=" * 70)

    # 1. Fetch live schedule from TVmaze
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    raw_schedule = fetch_tvmaze_schedule(today_str)

    if not raw_schedule:
        print("[TVmaze Pipeline] No listings returned for today.")
        return

    # 2. Connect to Cloud SQL
    connector = Connector()
    try:
        conn = get_db_connection(connector)
        with conn.cursor() as cursor:
            # 3. Setup Tables
            init_schema(cursor)
            
            # Clear previous programs for clean daily refresh
            cursor.execute("DELETE FROM programs;")

            # 4. Process and Ingest Data
            channel_id_map = {}
            imported_programs = 0

            for item in raw_schedule:
                show = item.get("show") or {}
                network = show.get("network") or show.get("webChannel") or {}
                channel_name = network.get("name") or "General Broadcast"
                country = (network.get("country") or {}).get("name", "US") if isinstance(network.get("country"), dict) else "US"
                tz = (network.get("country") or {}).get("timezone", "UTC") if isinstance(network.get("country"), dict) else "UTC"

                # Ensure channel exists
                if channel_name not in channel_id_map:
                    cursor.execute("""
                        INSERT INTO channels (name, country, timezone)
                        VALUES (%s, %s, %s)
                        ON DUPLICATE KEY UPDATE id=LAST_INSERT_ID(id);
                    """, (channel_name, country, tz))
                    channel_id = cursor.lastrowid
                    if not channel_id:
                        cursor.execute("SELECT id FROM channels WHERE name = %s;", (channel_name,))
                        row = cursor.fetchone()
                        channel_id = row[0] if row else None
                    channel_id_map[channel_name] = channel_id

                channel_id = channel_id_map[channel_name]

                # Format Show / Episode Information
                show_title = show.get("name", "Unknown Program")
                episode_name = item.get("name") or ""
                genres_list = show.get("genres") or []
                genres_str = ", ".join(genres_list) if genres_list else "General"
                language = show.get("language") or "English"
                runtime = item.get("runtime") or 30

                # Compute Start & End timestamps
                airstamp = item.get("airstamp")
                if airstamp:
                    start_time = airstamp
                    try:
                        start_dt = datetime.fromisoformat(airstamp)
                        end_dt = start_dt + timedelta(minutes=runtime)
                        end_time = end_dt.isoformat()
                    except Exception:
                        end_time = start_time
                else:
                    airdate = item.get("airdate", today_str)
                    airtime = item.get("airtime", "00:00")
                    start_time = f"{airdate}T{airtime}:00Z"
                    end_time = f"{airdate}T{airtime}:00Z"

                summary = item.get("summary") or show.get("summary") or ""
                clean_desc = clean_html(summary)

                cursor.execute("""
                    INSERT INTO programs (
                        channel_id, channel_name, title, episode_name, 
                        genres, start_time, end_time, description, language, runtime, airdate
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s);
                """, (
                    channel_id, channel_name, show_title, episode_name,
                    genres_str, start_time, end_time, clean_desc, language, runtime, item.get("airdate", today_str)
                ))
                imported_programs += 1

            conn.commit()

            # 5. Verification Queries
            cursor.execute("SELECT COUNT(*) FROM channels;")
            total_channels = cursor.fetchone()[0]

            cursor.execute("SELECT COUNT(*) FROM programs;")
            total_programs = cursor.fetchone()[0]

            # Sample Channels
            cursor.execute("SELECT name, country FROM channels LIMIT 5;")
            sample_channels = cursor.fetchall()

            # Sample Programs
            cursor.execute("SELECT channel_name, title, genres, start_time FROM programs LIMIT 5;")
            sample_programs = cursor.fetchall()

        conn.close()

        print("\n" + "=" * 70)
        print(" SYNCHRONIZATION AUDIT REPORT")
        print("=" * 70)
        print(f"  • Active Channels Ingested:  {total_channels}")
        print(f"  • Programs/Episodes Seeded:  {total_programs}")
        print(f"  • Source Provider:           TVmaze Live Schedule API")
        print(f"  • Database:                  epg_db (Cloud SQL MySQL 8.4)")
        print("-" * 70)
        print(" Sample Channels Ingested:")
        for ch in sample_channels:
            print(f"   📺 {ch[0]} ({ch[1]})")
        print("-" * 70)
        print(" Sample Programs Ingested:")
        for p in sample_programs:
            print(f"   🎬 [{p[0]}] {p[1]} | Genre: {p[2]} | Start: {p[3]}")
        print("=" * 70)
        print(" Pipeline execution completed successfully! ✅\n")

    finally:
        connector.close()

if __name__ == "__main__":
    sync_epg_data()
