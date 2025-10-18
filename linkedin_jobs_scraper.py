#!/usr/bin/env python3
"""
LinkedIn Jobs Scraper using CrewAI SeleniumScrapingTool
Extracts job listings with anti-bot delays and optional authentication
"""

import argparse
import json
import os
import random
import sys
import time
from dataclasses import dataclass, asdict
from datetime import datetime
from typing import Dict, List, Optional
from urllib.parse import quote_plus, urlencode

import pandas as pd
from bs4 import BeautifulSoup
from crewai_tools import SeleniumScrapingTool
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException, WebDriverException
from webdriver_manager.chrome import ChromeDriverManager
from dotenv import load_dotenv


@dataclass
class JobItem:
    title: str
    company: str
    location: str
    listed_time: str
    workplace_type: str
    job_url: str
    description: str
    scraped_date: str  # Date when scraped (YYYY-MM-DD)
    scraped_time: str   # Time when scraped (HH:MM:SS)
    search_keywords: str  # What was searched for
    search_location: str  # Where was searched


class LinkedInScraper:
    """Enhanced LinkedIn scraper with session management and authentication"""
    
    def __init__(self, headless: bool = True, use_auth: bool = False, session_file: str = "linkedin_session.json"):
        self.driver = None
        self.headless = headless
        self.use_auth = use_auth
        self.wait = None
        self.session_file = session_file
        self.is_logged_in = False
        
    def save_session(self):
        """Save current session cookies and state"""
        if not self.driver:
            return False
            
        try:
            cookies = self.driver.get_cookies()
            session_data = {
                "cookies": cookies,
                "is_logged_in": self.is_logged_in,
                "timestamp": time.time()
            }
            with open(self.session_file, 'w') as f:
                json.dump(session_data, f)
            print(f"Session saved to {self.session_file}")
            return True
        except Exception as e:
            print(f"Failed to save session: {e}")
            return False
    
    def load_session(self):
        """Load saved session cookies and state"""
        try:
            with open(self.session_file, 'r') as f:
                session_data = json.load(f)
            
            # Check if session is not too old (24 hours)
            if time.time() - session_data.get("timestamp", 0) > 86400:
                print("Saved session is too old, will need fresh login")
                return False
            
            cookies = session_data.get("cookies", [])
            if cookies and self.driver:
                # First navigate to LinkedIn domain to set cookies
                self.driver.get("https://www.linkedin.com")
                for cookie in cookies:
                    try:
                        self.driver.add_cookie(cookie)
                    except Exception as e:
                        print(f"Failed to add cookie: {e}")
                
                # Test if session is still valid
                self.driver.get("https://www.linkedin.com/feed/")
                time.sleep(3)
                
                # Check if we're redirected to login (session invalid)
                if "login" in self.driver.current_url:
                    print("Saved session is invalid, will need fresh login")
                    return False
                
                self.is_logged_in = session_data.get("is_logged_in", False)
                print("Successfully loaded saved session")
                return True
                
        except FileNotFoundError:
            print("No saved session found")
            return False
        except Exception as e:
            print(f"Failed to load session: {e}")
            return False
    
    def setup_driver(self):
        """Setup Chrome WebDriver with optimal settings"""
        chrome_options = Options()
        
        if self.headless:
            chrome_options.add_argument("--headless")
        
        # Anti-detection options
        chrome_options.add_argument("--no-sandbox")
        chrome_options.add_argument("--disable-dev-shm-usage")
        chrome_options.add_argument("--disable-blink-features=AutomationControlled")
        chrome_options.add_experimental_option("excludeSwitches", ["enable-automation"])
        chrome_options.add_experimental_option('useAutomationExtension', False)
        chrome_options.add_argument("--user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
        
        # Performance options
        chrome_options.add_argument("--disable-images")
        # Note: JavaScript is required for LinkedIn to work properly
        
        try:
            service = Service(ChromeDriverManager().install())
            self.driver = webdriver.Chrome(service=service, options=chrome_options)
            self.driver.execute_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
            self.wait = WebDriverWait(self.driver, 15)
            return True
        except Exception as e:
            print(f"Failed to setup WebDriver: {e}")
            return False
    
    def login_to_linkedin(self, email: str, password: str) -> bool:
        """Login to LinkedIn with manual intervention support for captcha/2FA"""
        if not self.driver:
            print("WebDriver not initialized")
            return False
            
        try:
            print("Logging into LinkedIn...")
            self.driver.get("https://www.linkedin.com/login")
            
            # Wait for login form
            email_field = self.wait.until(EC.presence_of_element_located((By.ID, "username")))
            password_field = self.driver.find_element(By.ID, "password")
            
            # Enter credentials
            email_field.send_keys(email)
            password_field.send_keys(password)
            
            # Click login button
            login_button = self.driver.find_element(By.XPATH, "//button[@type='submit']")
            login_button.click()
            
            # Wait a bit for potential redirects
            time.sleep(3)
            
            # Check for various login states
            current_url = self.driver.current_url
            
            if "challenge" in current_url or "captcha" in current_url.lower():
                print("\n🔐 CAPTCHA or Challenge detected!")
                print("Please complete the verification manually in the browser.")
                print("The browser will remain open for you to complete the verification.")
                print("Press Enter when you have completed the verification...")
                input()
                
            elif "two-step" in current_url or "verification" in current_url:
                print("\n📱 2FA/OTP Verification detected!")
                print("Please check your email/SMS for the verification code.")
                print("Enter the code in the browser and complete verification.")
                print("Press Enter when you have completed the verification...")
                input()
                
            elif "feed" in current_url or "mynetwork" in current_url:
                print("Successfully logged into LinkedIn")
                self.is_logged_in = True
                self.save_session()
                return True
            
            # Final check - wait a bit more and verify login
            time.sleep(5)
            current_url = self.driver.current_url
            
            if "feed" in current_url or "mynetwork" in current_url or "linkedin.com" in current_url:
                print("Successfully logged into LinkedIn")
                self.is_logged_in = True
                self.save_session()
                return True
            else:
                print(f"Login may have failed. Current URL: {current_url}")
                return False
            
        except TimeoutException:
            print("Login timeout - check credentials or LinkedIn's response")
            return False
        except Exception as e:
            print(f"Login failed: {e}")
            return False
    
    def get_page_html(self, url: str) -> str:
        """Get HTML content from a URL using the persistent driver"""
        if not self.driver:
            return ""
            
        try:
            self.driver.set_page_load_timeout(30)  # 30 second timeout
            self.driver.get(url)
            # Wait for page to load
            time.sleep(random.uniform(2, 4))
            return self.driver.page_source
        except Exception as e:
            print(f"Failed to get page HTML for {url}: {e}")
            return ""
    
    def close(self):
        """Close the WebDriver"""
        if self.driver:
            self.driver.quit()
            self.driver = None


def build_search_url(job_title: str, location: Optional[str]) -> str:
    """Build LinkedIn Jobs search URL with parameters"""
    base = "https://www.linkedin.com/jobs/search/"
    params: Dict[str, str] = {
        "keywords": job_title,
    }
    if location:
        params["location"] = location
    return f"{base}?{urlencode(params, quote_via=quote_plus)}"


def init_selenium_tool(cookie_dict: Optional[Dict[str, str]], wait_time: int, return_html: bool) -> SeleniumScrapingTool:
    """Initialize CrewAI SeleniumScrapingTool with optional cookies"""
    cookie_payload = None
    if cookie_dict:
        cookie_payload = [{"name": k, "value": v} for k, v in cookie_dict.items()]
    return SeleniumScrapingTool(
        website_url=None,
        css_element="html",
        cookie=cookie_payload,
        wait_time=wait_time,
        return_html=return_html,
    )


def read_cookies_from_file(path: Optional[str]) -> Optional[Dict[str, str]]:
    """Read cookies from JSON file"""
    if not path:
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return {str(k): str(v) for k, v in data.items() if isinstance(k, str) and isinstance(v, (str, int))}
    except Exception as e:
        print(f"Warning: Could not read cookies from {path}: {e}")
        return None


def extract_job_info_smart(li_element) -> Dict[str, str]:
    """Smart extraction of job info using multiple strategies"""
    title = ""
    company = ""
    location = ""
    listed_time = ""
    job_url = ""
    
    # Strategy 1: Look for any link that contains job ID
    links = li_element.find_all("a", href=True)
    for link in links:
        href = link.get("href", "")
        if "/jobs/view/" in href or "linkedin.com/jobs" in href:
            job_url = href.split("?")[0]
            if job_url.startswith("/"):
                job_url = f"https://www.linkedin.com{job_url}"
            elif not job_url.startswith("http"):
                job_url = f"https://www.linkedin.com/{job_url}"
            
            # Try to get title from the link text
            if not title and link.get_text(strip=True):
                title = link.get_text(strip=True)
                # Clean up duplicated text
                words = title.split()
                if len(words) > 1:
                    # Check if first half is same as second half
                    mid = len(words) // 2
                    if words[:mid] == words[mid:]:
                        title = ' '.join(words[:mid])
            break
    
    # Strategy 2: Look for text patterns that might be titles
    if not title:
        # Look for any text that might be a job title (usually longer text)
        all_text_elements = li_element.find_all(string=True, recursive=True)
        for text in all_text_elements:
            text = text.strip()
            if len(text) > 10 and len(text) < 100 and not any(x in text.lower() for x in ['linkedin', 'apply', 'view', 'ago', 'days', 'weeks', 'months']):
                title = text
                break
    
    # Strategy 3: Look for location patterns
    if not location:
        # Look for common location patterns
        location_patterns = [
            r'\b[A-Z][a-z]+,\s*[A-Z]{2}\b',  # City, State
            r'\b[A-Z][a-z]+,\s*[A-Z][a-z]+\b',  # City, Country
            r'\([^)]*\)',  # Anything in parentheses (often workplace type)
        ]
        import re
        all_text = li_element.get_text()
        for pattern in location_patterns:
            matches = re.findall(pattern, all_text)
            if matches:
                location = matches[0]
                break
    
    # Strategy 4: Look for company names (usually shorter text)
    if not company:
        text_elements = li_element.find_all(string=True, recursive=True)
        for text in text_elements:
            text = text.strip()
            if 3 < len(text) < 50 and not any(x in text.lower() for x in ['linkedin', 'apply', 'view', 'ago', 'days', 'weeks', 'months', 'remote', 'onsite', 'hybrid']):
                if text != title:  # Don't use the same text as title
                    company = text
                    break
    
    return {
        "title": title,
        "company": company,
        "location": location,
        "listed_time": listed_time,
        "job_url": job_url
    }


def extract_list_jobs(html: str) -> List[Dict[str, str]]:
    """Extract job listings from search results HTML"""
    soup = BeautifulSoup(html, "lxml")

    results = []
    list_ul = soup.select_one("ul.jobs-search__results-list")
    if not list_ul:
        list_ul = soup.select_one("main ul")

    if not list_ul:
        return results

    for idx, li in enumerate(list_ul.select("li")):
        # Use smart extraction
        job_info = extract_job_info_smart(li)
        
        # Debug: Print what we found
        if idx < 2:  # Only debug first 2 jobs
            print(f"Debug Job {idx+1}: title='{job_info['title']}', company='{job_info['company']}', location='{job_info['location']}', url='{job_info['job_url']}'")
        
        if job_info['title'] or job_info['company'] or job_info['job_url']:
            results.append(job_info)

    return results


def extract_detail_fields(html: str) -> Dict[str, str]:
    """Extract workplace type and description from job detail page"""
    soup = BeautifulSoup(html, "lxml")
    workplace_type = ""
    description = ""

    # Workplace type
    wt_el = (
        soup.select_one(".job-details-jobs-unified-top-card__workplace-type")
        or soup.select_one(".jobs-unified-top-card__workplace-type")
    )
    if wt_el:
        workplace_type = wt_el.get_text(strip=True)

    # Description
    desc_el = soup.select_one("#job-details") or soup.select_one(".jobs-description-content__text") or soup.select_one(".jobs-box__html-content")
    if desc_el:
        description = desc_el.get_text(separator="\n", strip=True)

    return {"workplace_type": workplace_type, "description": description}


def randomized_delay(min_s: float = 0.8, max_s: float = 2.2):
    """Add randomized delay to avoid bot detection"""
    time.sleep(random.uniform(min_s, max_s))


def backoff_delay(attempt: int):
    """Simple exponential backoff with jitter"""
    base = min(2 ** attempt, 16)
    time.sleep(base + random.uniform(0.2, 1.0))


def scrape_linkedin_jobs(job_title: str, location: Optional[str], limit: int, 
                        cookies_path: Optional[str], email: Optional[str] = None, 
                        password: Optional[str] = None, headless: bool = True) -> List[JobItem]:
    """Main scraping function using enhanced LinkedInScraper with session management"""
    
    # Initialize the enhanced scraper
    scraper = LinkedInScraper(headless=headless, use_auth=bool(email and password))
    
    try:
        # Setup WebDriver
        if not scraper.setup_driver():
            raise Exception("Failed to initialize WebDriver")
        
        # Try to load existing session first
        session_loaded = scraper.load_session()
        
        # Login if credentials provided and no valid session
        if email and password and not session_loaded:
            if not scraper.login_to_linkedin(email, password):
                print("Warning: Login failed, continuing without authentication")
        elif session_loaded:
            print("Using saved session - no login required")
        
        search_url = build_search_url(job_title, location)
        print(f"Searching: {search_url}")
        
        # Fetch list HTML with retries
        attempt = 0
        list_html = ""
        while attempt < 3:
            try:
                print("Fetching job listings...")
                list_html = scraper.get_page_html(search_url)
                if list_html:
                    break
            except Exception as e:
                attempt += 1
                print(f"Attempt {attempt} failed: {e}")
                if attempt >= 3:
                    raise
                backoff_delay(attempt)
        
        if not list_html:
            raise Exception("Failed to fetch job listings page")

        list_jobs = extract_list_jobs(list_html)
        print(f"Found {len(list_jobs)} job listings")

        jobs: List[JobItem] = []
        seen_urls = set()

        for idx, base in enumerate(list_jobs):
            if len(jobs) >= limit:
                break

            job_url = base.get("job_url", "")
            if not job_url or job_url in seen_urls:
                continue
            seen_urls.add(job_url)

            print(f"Processing job {len(jobs) + 1}/{min(limit, len(list_jobs))}: {base.get('title', 'Unknown')}")

            # Anti-bot randomized delay per job fetch
            randomized_delay(1.0, 2.6)

            # Fetch detail page HTML using persistent session
            detail_html = scraper.get_page_html(job_url)
            
            workplace_type = ""
            description = ""
            if detail_html:
                details = extract_detail_fields(detail_html)
                workplace_type = details.get("workplace_type", "")
                description = details.get("description", "")

            # Get current timestamp
            now = datetime.now()
            scraped_date = now.strftime("%Y-%m-%d")
            scraped_time = now.strftime("%H:%M:%S")
            
            job = JobItem(
                title=base.get("title", ""),
                company=base.get("company", ""),
                location=base.get("location", ""),
                listed_time=base.get("listed_time", ""),
                workplace_type=workplace_type,
                job_url=job_url,
                description=description,
                scraped_date=scraped_date,
                scraped_time=scraped_time,
                search_keywords=job_title,
                search_location=location or "Any",
            )

            # Keep only meaningful entries
            if job.title or job.company:
                jobs.append(job)

        return jobs
        
    finally:
        # Save session before closing
        if scraper.is_logged_in:
            scraper.save_session()
        # Always close the WebDriver
        scraper.close()


def save_outputs_enhanced(jobs: List[JobItem], csv_path: str, json_path: str):
    """Save results to both CSV and JSON formats with duplicate detection and appending"""
    if not jobs:
        print("No jobs to save")
        return
    
    rows = [asdict(j) for j in jobs]
    
    # Handle CSV file
    existing_jobs = set()
    if os.path.exists(csv_path):
        try:
            existing_df = pd.read_csv(csv_path)
            existing_jobs = set(existing_df['job_url'].dropna())
            print(f"Found {len(existing_jobs)} existing jobs in CSV")
        except Exception as e:
            print(f"Warning: Could not read existing CSV: {e}")
    
    # Filter out duplicates
    new_jobs = [job for job in rows if job['job_url'] not in existing_jobs]
    duplicate_count = len(rows) - len(new_jobs)
    
    if duplicate_count > 0:
        print(f"Filtered out {duplicate_count} duplicate jobs")
    
    if new_jobs:
        # Append new jobs to CSV
        df_new = pd.DataFrame(new_jobs)
        if os.path.exists(csv_path):
            df_existing = pd.read_csv(csv_path)
            df_combined = pd.concat([df_existing, df_new], ignore_index=True)
        else:
            df_combined = df_new
        
        df_combined.to_csv(csv_path, index=False, encoding="utf-8-sig")
        print(f"Added {len(new_jobs)} new jobs to CSV: {csv_path}")
    else:
        print("No new jobs to add to CSV")
    
    # Handle JSON file
    existing_json_data = []
    if os.path.exists(json_path):
        try:
            with open(json_path, "r", encoding="utf-8") as f:
                existing_json_data = json.load(f)
            print(f"Found {len(existing_json_data)} existing jobs in JSON")
        except Exception as e:
            print(f"Warning: Could not read existing JSON: {e}")
    
    # Filter duplicates for JSON
    existing_urls = {job.get('job_url', '') for job in existing_json_data}
    new_json_jobs = [job for job in rows if job['job_url'] not in existing_urls]
    
    if new_json_jobs:
        # Append new jobs to JSON
        combined_json_data = existing_json_data + new_json_jobs
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(combined_json_data, f, ensure_ascii=False, indent=2)
        print(f"Added {len(new_json_jobs)} new jobs to JSON: {json_path}")
    else:
        print("No new jobs to add to JSON")


def save_outputs(jobs: List[JobItem], csv_path: str, json_path: str):
    """Save results to both CSV and JSON formats"""
    rows = [asdict(j) for j in jobs]
    
    # CSV
    df = pd.DataFrame(rows)
    df.to_csv(csv_path, index=False, encoding="utf-8-sig")
    print(f"Saved CSV: {csv_path}")
    
    # JSON
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=2)
    print(f"Saved JSON: {json_path}")


def main():
    # Load environment variables from .env file
    load_dotenv()
    
    parser = argparse.ArgumentParser(description="LinkedIn Jobs scraper with enhanced session management")
    parser.add_argument("--job-title", required=True, help="Job title keywords, e.g. \"Data Scientist\"")
    parser.add_argument("--location", default="", help="Optional location, e.g. \"United States\"")
    parser.add_argument("--limit", type=int, default=50, help="Max jobs to fetch")
    parser.add_argument("--cookies", default="", help="Path to linkedin_cookies.json for authenticated scraping (optional)")
    parser.add_argument("--email", default="", help="LinkedIn email for authentication (overrides .env file)")
    parser.add_argument("--password", default="", help="LinkedIn password for authentication (overrides .env file)")
    parser.add_argument("--no-headless", action="store_true", help="Run browser in visible mode (for debugging)")
    parser.add_argument("--clear-session", action="store_true", help="Clear saved session and force fresh login")
    parser.add_argument("--append-mode", action="store_true", help="Append to existing files instead of overwriting (with duplicate detection)")
    parser.add_argument("--out-csv", default="jobs.csv", help="CSV output path")
    parser.add_argument("--out-json", default="jobs.json", help="JSON output path")
    args = parser.parse_args()

    # Get credentials from .env file or command line arguments
    email = args.email.strip() if args.email else os.getenv("LINKEDIN_EMAIL")
    password = args.password.strip() if args.password else os.getenv("LINKEDIN_PASSWORD")
    
    # Get headless mode from .env file or command line
    headless = not args.no_headless
    if os.getenv("HEADLESS_MODE", "true").lower() == "false":
        headless = False
    
    # Clear session if requested
    if args.clear_session:
        session_file = "linkedin_session.json"
        if os.path.exists(session_file):
            os.remove(session_file)
            print("Saved session cleared")
    
    # Check if credentials are available
    if not email or not password:
        print("No LinkedIn credentials found!")
        print("Please add your credentials to the .env file:")
        print("LINKEDIN_EMAIL=your_email@example.com")
        print("LINKEDIN_PASSWORD=your_password")
        print("\nOr use command line arguments: --email and --password")
        print("Continuing without authentication (limited access)...")
        email = None
        password = None
    else:
        print(f"Using LinkedIn credentials for: {email}")

    try:
        jobs = scrape_linkedin_jobs(
            job_title=args.job_title,
            location=(args.location.strip() or None),
            limit=args.limit,
            cookies_path=(args.cookies.strip() or None),
            email=email,
            password=password,
            headless=headless,
        )
        if args.append_mode:
            save_outputs_enhanced(jobs, csv_path=args.out_csv, json_path=args.out_json)
        else:
            save_outputs(jobs, csv_path=args.out_csv, json_path=args.out_json)
        print(f"\nScraping completed: {len(jobs)} jobs extracted")
        if len(jobs) == 0:
            print("No jobs found. The page structure may have changed or results require pagination.", file=sys.stderr)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    random.seed()
    main()
