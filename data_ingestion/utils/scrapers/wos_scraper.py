from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.common.by import By 
from utils.scrapers.driver import connect
from bs4 import BeautifulSoup
from datetime import datetime
from subprocess import call
from random import randint
from sys import platform
from pathlib import Path
from tqdm import tqdm
import pandas as pd
import logging
import math
import time
import glob
import sys
import re
import os

# set logging verbosity 
logging.basicConfig(stream=sys.stdout, level=logging.INFO)  # set to logging.DEBUG in development
logger = logging.getLogger()

class WosScraper(object):

    def __init__(self
        ,driver
        ,start_date = "2000-01-01"
        ,end_date = datetime.today().strftime('%Y-%m-%d')
        ,affiliation = ['NASA*','Jet Propulsion Laboratory', 'JPL']
        ,document_type = ['Article']
        ,topic = []
        ,export_chunk=1000
        ,home_page='https://www.webofscience.com/wos/woscc/basic-search'
        ,num_results=None
        ,total_iters=None
        ,current_iter=None
        ,start_range=None
        ,end_range=None
    ):

        self.driver = driver
        self.start_date = start_date
        self.end_date = end_date
        self.affiliation = affiliation
        self.document_type = document_type
        self.topic = topic 
        self.export_chunk = export_chunk
        self.home_page = home_page
        self.num_results = num_results
        self.total_iters = total_iters
        self.current_iter = current_iter
        self.start_range = start_range
        self.end_range = end_range

    def accept_cookies(self):

        # Close cookie window ('Accept all' does not work on VM for some reason) 
        try:
            time.sleep(10)
            self.pop_up_scan()
            self.driver.find_element_by_xpath('//*[@id="onetrust-close-btn-container"]').click()
            time.sleep(10)
        except:
            raise

    def close_pop_up(self):

        '''
        Scans page for pop-up elements that interfere with scraper functionality
        '''

        time.sleep(15)
        soup = BeautifulSoup(self.driver.page_source,'lxml')
        self.pop_up = soup.find('button', id=re.compile('pendo-close-guide'))
        self.driver.find_element_by_id(self.pop_up['id']).click()
        logging.info("Pop-up dismissed!")


    def pop_up_scan(self):

        '''
        Closes pop-up elements until no more are found
        '''

        try:
            self.close_pop_up()
            while self.pop_up != None:
                try:
                    self.close_pop_up()
                except:
                    pass
        except:
            pass

    def initialize(self):

        '''
        Load home page and close pop-up windows
        '''

        self.driver.get(self.home_page)
        self.pop_up_scan()

    def filter_search_field(self,dropdown_label,search_category,addl_label=None):

        '''
        This function selects search field from list
    
        :param dropdown_label: Aria-label used to locate search field drop-down (found in HTML)
        :param search_category: Name of field to search on (i.e. Affiliation, Document Type, Publication Date, Topic)
        :param addl_label: If addl_label=True, driver will click "Add Row" or "Add Date Range" to include an additional search criteria
        '''

        self.pop_up_scan()

        if addl_label:
            if dropdown_label == "Publication Date":
                # Special condition for date range ("Add Date Range" button vs "Add Row")
                self.driver.find_element_by_css_selector('.add-timespan-row').click()

            else: 
                # Add regular search condition
                self.driver.find_element_by_css_selector('.add-row').click()

        # Click on search type drop-down
        self.driver.find_element_by_css_selector(f'[aria-label="{dropdown_label}"]').click()
            
        # Select desired search type
        if dropdown_label=="Publication Date":
            self.driver.find_element_by_css_selector(f'[aria-label="{search_category}"]').click()
        else:
            self.driver.find_element_by_css_selector(f'[title="{search_category}"]').click()

    def search_criteria(self
        ,search_type
        ,search_box_label=None
        ,search_term=None
        ,fromDate=None
        ,toDate=None
        ,addl_term=None):

        '''
        This function allows user to adjust Web of Science Search Criteria

        :param search_type: Can be set to one of the following options -
            :: "free-search": For filtering free-text fields like "Affiliation" 
            :: "dropdown": For filtering fields with a pre-defined dropdown list like "Document Type"
            :: "date-range": For filtering fields that require a date-range like "Publication Date"
        :param search_box_label: Aria-label for free text search box (found in HTML). This must be set if search_type="free-search" or "dropdown"
        :param search_term: Search term entered in search box (:param search_box_label:)
        :param fromDate: A date value ('%Y-%m-%d') after which we desire search results. This must be set if search_type="date-range"
        :param toDate: A date value ('%Y-%m-%d) before which we esire search results. This must be set if search_type="date-range"
        :param addl_term: If addl_term=True, another search criteria will be added before search is executed. 

        '''

        self.pop_up_scan()

        if search_type in ['free-search','dropdown']:
            # Locate free-text search box
            search_box = self.driver.find_element_by_css_selector(f'[aria-label="{search_box_label}"]')
            # If applicable, clear previous search
            search_box.clear()
            # Enter search term
            search_box.send_keys(search_term)

            if search_type == 'dropdown':
                time.sleep(3)
                search_box.send_keys(Keys.TAB)

        elif search_type == 'date-range':

            fromDate = self.driver.find_element_by_css_selector('[data-ta="search-timespan-start-input"]')
            fromDate.click()
            fromDate.send_keys(self.start_date)
            toDate = self.driver.find_element_by_css_selector('[data-ta="search-timespan-end-input"]')
            toDate.click()
            toDate.send_keys(self.end_date)

        if not addl_term:
            self.driver.find_element_by_css_selector('[data-ta="run-search"]').click()

    def set_search_criteria(self):

        ''' Set filters -
            :Affiliation = self.affiliation:
            :Document Type = self.document_type
            :Date range = self.start_date - self.end_date:
            :Topic = self.topic:
        '''

        def handle_operators(lsts):

            '''
            Construct search string for each parameter based on number of conditions
            '''

            lst_ln = len(lsts)

            if lst_ln > 1:
                search_string = ' OR '.join(['"{}"'.format(lst) for lst in lsts])
                search_string = f"({search_string})"
            else:
                search_string = lsts[0]

            return search_string

        # Toggle Advanced Search
        self.driver.find_element_by_xpath('//*[@id="advanced-search-toggle"]').click()

        # Initialize search box number
        search_box_num=1

        # Apply all Affiliation filters (if applicable)
        if self.affiliation:
            
            affil_search_string = handle_operators(self.affiliation)
            
            self.filter_search_field('Select search field All Fields','Affiliation')
            self.search_criteria('free-search',f'Search box {search_box_num}',affil_search_string,addl_term=True)
            
            search_box_num+=1    
            time.sleep(3)

        # Apply all Document Type filters (if applicable)
        if self.document_type:
            doc_search_string = handle_operators(self.document_type)
            
            self.filter_search_field('Select search field All Fields','Document Type',addl_label=True)
            self.search_criteria('dropdown',f'Search box {search_box_num}',doc_search_string,addl_term=True)
            
            search_box_num+=1
            time.sleep(3)
        
        # Apply all Topic Filters
        if self.topic:
            topic_search_string = handle_operators(self.topic)

            self.filter_search_field('Select search field All Fields','Topic',addl_label=True)
            self.search_criteria('dropdown',f'Search box {search_box_num}',topic_search_string,addl_term=True)
            
            time.sleep(3)
        
        self.filter_search_field('Publication Date','Custom',addl_label=True)
        self.search_criteria('date-range','Publication Date')
    
    def total_num_results(self):

        '''
        Stores total number of search results as variable. 
        Number of search results will be used to calculate the number of iterations required
        to download the files in chunks of 1,000

        '''
        self.pop_up_scan()

        attempt = 1 
        while (not self.num_results) & (attempt <= 10):
            try:
                self.num_results = int(self.driver.find_element_by_css_selector('.brand-blue').text.replace(",",''))
                logging.info(f"Total number of results: {self.num_results}")
            except:
                logging.info(f"Issue grabbing total number of results: attempt #{attempt}")
                logging.info("Sleep 5 seconds and try again...")
                time.sleep(5)
                attempt += 1
                continue

    def define_export_range(self):

        '''
        Web of Science only allows exports in chunks of 1,000 records. 
        This function updates the export range as it works through the required number of chunks
        '''

        self.pop_up_scan()

        start_range_input = self.driver.find_element_by_css_selector('[aria-label="Input starting record range"]')
        end_range_input = self.driver.find_element_by_css_selector('[aria-label="Input ending record range. A maximum of 1000 records can be exported at one time.')
        # Clear existing range
        start_range_input.clear()
        end_range_input.clear()    
        # Update range
        start_range_input.send_keys(self.start_range)
        end_range_input.send_keys(self.end_range)

    def random_sleeper(self):

        ''' 
        Defines a random amount of time to wait until next export. (Prevents IP blocking)
        '''
        sleep_time = randint(10,30)
        logging.info(f'Waiting {sleep_time} seconds before next export...')
        time.sleep(sleep_time)

    def count_files(self):

        '''
        Check how many files are in Download directory before next export
        '''

        num_files = len([name for name in os.listdir(self.download_dir) if "savedrecs" in name])

        return num_files

    def comp_file_count(self):

        '''
        Ensures that number of files in Download dir increases by 1 after export
        '''
        current_num_files = self.count_files()

        while self.prev_num_files == current_num_files:
            logging.info("Waiting for file to finish downloading. Sleeping 10 seconds and checking Download directory file count again.")
            time.sleep(10)
            current_num_files = self.count_files()

    def export_result_chunk(self):
        
        # Exports results to excel files 1000 records at a time
        logging.info(f'Iteration {self.current_iter}...')
        logging.info(f'Downloading records #{self.start_range}-#{self.end_range}...')

        # Scan for new pop-ups
        self.pop_up_scan()

        # Click the Export Button
        self.driver.find_element_by_xpath('//*[@id="snRecListTop"]/app-export-menu/div/button').click()
        # Select Excel Option
        self.driver.find_element_by_xpath('//*[@id="exportToExcelButton"]').click()
        # Select range of results to export
        action = ActionChains(self.driver)
        action.move_to_element(self.driver.find_element_by_xpath('//*[@id="radio3"]/label')).click().perform()
        # Define record range to export
        self.define_export_range()
        # Open 'Record Content' dropdown + select "Full Record" option
        self.driver.find_element_by_css_selector('[aria-label=" Author, Title, Source"]').click()
        self.driver.find_element_by_css_selector('[title="Full Record"]').click()
        time.sleep(5)

        # Current number of files in Download dir
        self.prev_num_files = self.count_files()

        # Click Export Button

        # For some reason the process fails on the last export unless we refresh the page first
        if self.current_iter == math.ceil(self.total_iters):
            logging.info('Final Iteration: Refreshing page, Clicking Export, and Sleeping 60 seconds')
            self.driver.refresh()
            self.pop_up_scan()
            time.sleep(10)
            self.driver.find_element_by_css_selector('div.flex-align:nth-child(3) > button:nth-child(1)').click()
            time.sleep(60)
        else:
            self.pop_up_scan()
            self.driver.find_element_by_css_selector('div.flex-align:nth-child(3) > button:nth-child(1)').click()
            time.sleep(10)

        # Ensures that file finishes downloading before driver closes
        # self.comp_file_count()

        # Sleep randnom amount of time before next export to avoid getting blocked
        self.random_sleeper()
    
    def export_all_result_chunks(self):

        time.sleep(5)

        # Number of iterations expected
        # If this is our first attempt to download documents, the number of iterations will be set to None
        # If the scraper errored out, the number of iterations will be set to the number we left off on
        if not self.total_iters:
            self.total_iters = (self.num_results / self.export_chunk)
        logging.info(f'Expecting {self.total_iters} export iterations.')
        
        # Initialize start range, end range, current iteration number
        if not self.start_range:
            self.start_range = 1
            self.current_iter = 1
            self.end_range = self.export_chunk

        # Initialize tqdm progress bar
        pbar = tqdm(total = self.total_iters)

        # Iterate through the entire result set
        while self.current_iter < (self.total_iters + 1):
            # Handling case where there are less than 1000 records and therefore "fewer than 1" iterations
            if self.end_range > self.num_results:
                self.end_range = self.num_results
            else:
                pass

            self.export_result_chunk()

            if (self.end_range + 1) < self.num_results:
                self.start_range = self.end_range + 1

            # WoS throws an error if you enter an end range that is greater than the total number of results
            if (self.end_range + self.export_chunk) > self.num_results:
                self.end_range = self.num_results
            else:
                self.end_range += self.export_chunk
            # Increase current iteration number by 1
            self.current_iter += 1
            pbar.update(1)

        pbar.close()

    def define_download_dir(self):

        '''
        The exported WOS Excel files are automatically placed in the Download directory

        '''

        if platform == "darwin":
            # Define Path to Downloads folder
            self.download_dir = Path.joinpath(Path(__file__).resolve().parents[6], 'Downloads')

        elif platform == "linux":
            self.download_dir = Path.joinpath(Path(__file__).resolve().parents[5], 'Downloads')

    def concat_downloads(self):
        '''
        Concatenate all Excel files in Download dir into one dataframe
        '''
        self.all_files = glob.glob(str(self.download_dir) + '/savedrec*.xls')

        logging.info("Scanning downloaded directory for corrupt files")
        # Sometimes there is an error downloading a file, so the file is empty. If thats the case, ignore the file and move on
        for file in self.all_files:

            fp = Path.joinpath(self.download_dir,file)

            if os.stat(fp).st_size <= 0:

                logging.info("Found a corrupt file (0 bits). Removing now...")
                os.remove(fp)
            
        self.df = pd.concat(pd.read_excel(f) for f in self.all_files if "savedrecs" in f)
        self.df.reset_index(drop=True,inplace=True)

    def clear_downloads(self):

        '''
        Remove all files from download directory to prevent duplicates 
        '''

        for file in self.all_files:
            os.remove(file)

    def app(self):

        self.initialize()
        self.define_download_dir()
        self.accept_cookies()
        self.set_search_criteria()
        self.total_num_results()
        self.export_all_result_chunks()
        self.concat_downloads()
        self.clear_downloads()
        
    def _run_app(self):

        try:
            self.app()
            
        except Exception as e:

            retry = 1
            logging.info(f"Encountered exception: {e}. Retry to download records #{self.start_range}-#{self.end_range}")
            logging.info(f"Retry #{retry}")

            condition = None
            while (condition != "complete") & (retry <= 25):
                try:
                    # Close current driver + open new instance
                    logging.info("Define new driver")
                    # Close current driver
                    self.driver.close()
                    # Shut down all instances of firefox
                    call("pkill -9 firefox",shell=True)
                    time.sleep(10)
                    # Define new driver + continue running app
                    self.driver = connect.define_driver()
                    self.app()
                    # If app finishes running successfully, set condition to complete
                    condition = "complete"
                # Allows us to manually kill the program if necessary
                except KeyboardInterrupt:
                    logging.info('Program manually stopped. Exiting now...')
                    exit()
                except Exception as e:
                    logging.info(f"Encountered exception: {e}. Retry to download records #{self.start_range}-#{self.end_range}")
                    logging.info(f"Retry #{retry}")
                    # If this is a transient issue, wait 30 seconds and then try again
                    if retry <= 10:
                        time.sleep(30)
                    # If the error continues, sleep for 5 minutes and then try again
                    elif (retry > 10) & (retry <= 25):
                        time.sleep(300)
                    retry += 1
                    continue

        return self.df







                
                
