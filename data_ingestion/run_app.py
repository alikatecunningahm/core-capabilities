### intialize logger
import logging

logging.basicConfig(
	level=logging.INFO,
	format="%(asctime)s [%(levelname)s] %(message)s",
	handlers=[
	logging.FileHandler("debug.log"),
	logging.StreamHandler()
	]
)

from utils.tqdm_progress import TqdmToLogger
logger = logging.getLogger("jcc_logger")
tqdm_out = TqdmToLogger(logger, level=logging.INFO)
### 

# imports 
from utils.config.open_yaml import open_yaml
from dotenv import load_dotenv
from pathlib import Path
from app import JCC_App
import os

def main():

	# Load env var
	load_dotenv()
	# Define path to config dictionary
	base_config_path = Path.joinpath(Path(__file__).resolve().parents[0],'config')
	configPath = Path.joinpath(base_config_path,'config.yaml')

	Run_JCC = JCC_App(os.getenv('TAG')
		,open_yaml(configPath,'sources')
		,os.getenv('SYNC_DEV_TO_PROD')
		,os.getenv('SYNC_PROD_TO_DEV')
		,os.getenv('UPDATE')
	)

	Run_JCC._run()

if __name__ == '__main__':
	main()

