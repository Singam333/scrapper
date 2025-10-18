#!/usr/bin/env python3
"""
Dice.com Jobs Scraper using CrewAI SeleniumScrapingTool
Extracts job listings from Dice.com with anti-bot delays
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
class DiceJobItem:
    title: str
    company: str
    location: str
    posted_time: str
    job_type: str
    job_url: str
    description: str
    salary_range: str
    skills: str
    scraped_date: str  # Date when scraped (YYYY-MM-DD)
    scraped_time: str   # Time when scraped (HH:MM:SS)
    search_keywords: str  # What was searched for
    search_location: str  # Where was searched


class DiceScraper:
    """Dice.com scraper with session management"""
    
    def __init__(self, headless: bool = True):
        self.driver = None
        self.headless = headless
        self.wait = None
        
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
        # Note: JavaScript is required for Dice.com to work properly
        
        try:
            service = Service(ChromeDriverManager().install())
            self.driver = webdriver.Chrome(service=service, options=chrome_options)
            self.driver.execute_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
            self.wait = WebDriverWait(self.driver, 15)
            return True
        except Exception as e:
            print(f"Failed to setup WebDriver: {e}")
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


def build_dice_search_url(job_title: str, location: Optional[str]) -> str:
    """Build Dice.com job search URL with parameters"""
    # Let's try the standard search URL format
    base = "https://www.dice.com/jobs"
    
    # Try different URL formats that Dice.com might use
    if location:
        # Format 1: Standard query parameters
        return f"{base}?q={quote_plus(job_title)}&l={quote_plus(location)}"
    else:
        return f"{base}?q={quote_plus(job_title)}"


def extract_dice_job_info(job_element) -> Dict[str, str]:
    """Smart extraction of job info from Dice.com job element"""
    title = ""
    company = ""
    location = ""
    posted_time = ""
    job_type = ""
    job_url = ""
    salary_range = ""
    skills = ""
    
    # Strategy 1: Look for job title and URL
    # Dice.com puts the title in aria-label and URL in href
    title_link = job_element.select_one("a[aria-label*='View Details for']")
    if title_link:
        # Extract title from aria-label
        aria_label = title_link.get("aria-label", "")
        if "View Details for" in aria_label:
            title = aria_label.split("View Details for ")[1].split(" (")[0]
        
        # Get job URL
        href = title_link.get("href", "")
        if href:
            if href.startswith("/"):
                job_url = f"https://www.dice.com{href}"
            elif href.startswith("http"):
                job_url = href
            else:
                job_url = f"https://www.dice.com/{href}"
    
    # Strategy 2: Look for company name
    company_selectors = [
        "[data-testid='company-name']",
        "[data-testid='company']",
        ".company-name",
        ".employer",
        "a[href*='/company/']",
        ".job-company",
        "[data-testid*='company']",
        "[class*='company']",
        "[class*='employer']"
    ]
    
    for selector in company_selectors:
        comp_el = job_element.select_one(selector)
        if comp_el:
            company = comp_el.get_text(strip=True)
            break
    
    # Strategy 3: Look for location
    location_selectors = [
        "[data-testid='job-location']",
        "[data-testid='location']",
        ".job-location",
        ".location",
        "[data-testid*='location']",
        "[class*='location']"
    ]
    
    for selector in location_selectors:
        loc_el = job_element.select_one(selector)
        if loc_el:
            location = loc_el.get_text(strip=True)
            break
    
    # Strategy 4: Look for posted time
    time_selectors = [
        "[data-testid='posted-date']",
        "[data-testid='date']",
        ".posted-date",
        ".job-posted",
        "time",
        "[data-testid*='date']",
        "[data-testid*='time']",
        "[class*='date']",
        "[class*='time']"
    ]
    
    for selector in time_selectors:
        time_el = job_element.select_one(selector)
        if time_el:
            posted_time = time_el.get_text(strip=True)
            break
    
    # Strategy 5: Look for job type/employment type
    type_selectors = [
        "[data-testid='job-type']",
        "[data-testid='type']",
        ".job-type",
        ".employment-type",
        ".job-category",
        "[data-testid*='type']",
        "[class*='type']"
    ]
    
    for selector in type_selectors:
        type_el = job_element.select_one(selector)
        if type_el:
            job_type = type_el.get_text(strip=True)
            break
    
    # Strategy 6: Look for salary information
    salary_selectors = [
        "[data-testid='salary']",
        "[data-testid='compensation']",
        ".salary",
        ".job-salary",
        ".compensation",
        "[data-testid*='salary']",
        "[class*='salary']"
    ]
    
    for selector in salary_selectors:
        salary_el = job_element.select_one(selector)
        if salary_el:
            salary_range = salary_el.get_text(strip=True)
            break
    
    # Strategy 7: Look for skills/technologies
    skills_selectors = [
        "[data-testid='skills']",
        "[data-testid='technologies']",
        ".skills",
        ".technologies",
        ".job-skills",
        "[data-testid*='skill']",
        "[class*='skill']"
    ]
    
    for selector in skills_selectors:
        skills_el = job_element.select_one(selector)
        if skills_el:
            skills = skills_el.get_text(strip=True)
            break
    
    return {
        "title": title,
        "company": company,
        "location": location,
        "posted_time": posted_time,
        "job_type": job_type,
        "job_url": job_url,
        "salary_range": salary_range,
        "skills": skills
    }


def extract_dice_jobs(html: str) -> List[Dict[str, str]]:
    """Extract job listings from Dice.com search results HTML"""
    soup = BeautifulSoup(html, "lxml")
    results = []
    
    # Look for job containers - Dice.com specific selectors
    job_containers = (
        soup.select("div[data-testid='job-card']") or
        soup.select("article[data-testid='job-card']") or
        soup.select(".job-card") or
        soup.select(".search-result") or
        soup.select("[data-testid='job-result']") or
        soup.select("div[class*='job']") or
        soup.select("li[class*='job']") or
        soup.select("div[class*='card']") or
        soup.select("div[class*='result']") or
        soup.select("div[class*='listing']")
    )
    
    if not job_containers:
        print("No job containers found. Checking page structure...")
        # Debug: print some HTML to understand structure
        print("Page title:", soup.title.get_text() if soup.title else "No title")
        print("First 500 chars of body:", soup.body.get_text()[:500] if soup.body else "No body")
        
        # Let's also check for any divs that might contain job info
        all_divs = soup.find_all("div")
        print(f"Total divs found: {len(all_divs)}")
        
        # Look for any divs with job-related classes or attributes
        job_like_divs = []
        for div in all_divs[:20]:  # Check first 20 divs
            class_attr = div.get("class", [])
            data_attr = div.get("data-testid", "")
            if any(keyword in str(class_attr).lower() for keyword in ["job", "card", "result", "listing"]) or \
               any(keyword in data_attr.lower() for keyword in ["job", "card", "result"]):
                job_like_divs.append(div)
        
        print(f"Found {len(job_like_divs)} job-like divs")
        if job_like_divs:
            print("Sample job-like div classes:", [div.get("class") for div in job_like_divs[:3]])
            print("Sample job-like div data-testid:", [div.get("data-testid") for div in job_like_divs[:3]])
        
        return results
    
    print(f"Found {len(job_containers)} job containers")
    
    for idx, job_element in enumerate(job_containers):
        job_info = extract_dice_job_info(job_element)
        
        # Debug: Print what we found for first few jobs
        if idx < 3:
            print(f"Debug Job {idx+1}: title='{job_info['title']}', company='{job_info['company']}', location='{job_info['location']}', url='{job_info['job_url']}'")
        
        if job_info['title'] or job_info['company'] or job_info['job_url']:
            results.append(job_info)
    
    return results


def extract_dice_job_description(html: str) -> str:
    """Extract job description from Dice.com job detail page"""
    soup = BeautifulSoup(html, "lxml")
    
    # Look for job description in various possible locations
    desc_selectors = [
        "[data-testid='job-description']",
        ".job-description",
        ".job-details",
        ".description",
        ".job-content",
        ".job-summary"
    ]
    
    for selector in desc_selectors:
        desc_el = soup.select_one(selector)
        if desc_el:
            return desc_el.get_text(separator="\n", strip=True)
    
    return ""


def randomized_delay(min_s: float = 0.8, max_s: float = 2.2):
    """Add randomized delay to avoid bot detection"""
    time.sleep(random.uniform(min_s, max_s))


def backoff_delay(attempt: int):
    """Simple exponential backoff with jitter"""
    base = min(2 ** attempt, 16)
    time.sleep(base + random.uniform(0.2, 1.0))


def scrape_dice_jobs(job_title: str, location: Optional[str], limit: int, 
                    headless: bool = True) -> List[DiceJobItem]:
    """Main scraping function for Dice.com jobs"""
    
    # Initialize the scraper
    scraper = DiceScraper(headless=headless)
    
    try:
        # Setup WebDriver
        if not scraper.setup_driver():
            raise Exception("Failed to initialize WebDriver")
        
        search_url = build_dice_search_url(job_title, location)
        print(f"Searching Dice.com: {search_url}")
        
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

        list_jobs = extract_dice_jobs(list_html)
        print(f"Found {len(list_jobs)} job listings")

        jobs: List[DiceJobItem] = []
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

            # Fetch detail page HTML for description
            detail_html = scraper.get_page_html(job_url)
            description = ""
            if detail_html:
                description = extract_dice_job_description(detail_html)
            
            # Get current timestamp
            now = datetime.now()
            scraped_date = now.strftime("%Y-%m-%d")
            scraped_time = now.strftime("%H:%M:%S")
            
            job = DiceJobItem(
                title=base.get("title", ""),
                company=base.get("company", ""),
                location=base.get("location", ""),
                posted_time=base.get("posted_time", ""),
                job_type=base.get("job_type", ""),
                job_url=job_url,
                description=description,
                salary_range=base.get("salary_range", ""),
                skills=base.get("skills", ""),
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
        # Always close the WebDriver
        scraper.close()


def save_dice_outputs_enhanced(jobs: List[DiceJobItem], csv_path: str, json_path: str):
    """Save Dice results to both CSV and JSON formats with duplicate detection and appending"""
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


def main():
    parser = argparse.ArgumentParser(description="Dice.com Jobs scraper with enhanced session management")
    parser.add_argument("--job-title", required=True, help="Job title keywords, e.g. \"Data Scientist\"")
    parser.add_argument("--location", default="", help="Optional location, e.g. \"United States\"")
    parser.add_argument("--limit", type=int, default=50, help="Max jobs to fetch")
    parser.add_argument("--no-headless", action="store_true", help="Run browser in visible mode (for debugging)")
    parser.add_argument("--append-mode", action="store_true", help="Append to existing files instead of overwriting (with duplicate detection)")
    parser.add_argument("--out-csv", default="dice_jobs.csv", help="CSV output path")
    parser.add_argument("--out-json", default="dice_jobs.json", help="JSON output path")
    args = parser.parse_args()

    # Get headless mode
    headless = not args.no_headless
    
    try:
        jobs = scrape_dice_jobs(
            job_title=args.job_title,
            location=(args.location.strip() or None),
            limit=args.limit,
            headless=headless,
        )
        
        if args.append_mode:
            save_dice_outputs_enhanced(jobs, csv_path=args.out_csv, json_path=args.out_json)
        else:
            # Simple save without append mode
            rows = [asdict(j) for j in jobs]
            df = pd.DataFrame(rows)
            df.to_csv(args.out_csv, index=False, encoding="utf-8-sig")
            print(f"Saved CSV: {args.out_csv}")
            
            with open(args.out_json, "w", encoding="utf-8") as f:
                json.dump(rows, f, ensure_ascii=False, indent=2)
            print(f"Saved JSON: {args.out_json}")
        
        print(f"\nScraping completed: {len(jobs)} jobs extracted")
        if len(jobs) == 0:
            print("No jobs found. The page structure may have changed or results require pagination.", file=sys.stderr)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    random.seed()
    main()
