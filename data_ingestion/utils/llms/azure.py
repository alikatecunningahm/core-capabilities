from langchain_openai.embeddings import AzureOpenAIEmbeddings
from langchain_openai.chat_models import AzureChatOpenAI
from azure.identity import ClientSecretCredential, get_bearer_token_provider, DefaultAzureCredential
from dotenv import load_dotenv
import os

class AzureSetUp():

	def __init__(self, temperature):

		self.temperature = temperature
		self.openai_api_type = "azure_ad"
		self.api_version = os.getenv("API_VERSION")
		self.api_endpoint = os.getenv("API_ENDPOINT")

	def _authenticate(self):

		''' 
		:: Obtain azure access token ::

		'''

		APIM_SUBSCRIPTION_KEY = os.getenv("APIM_SUBSCRIPTION_KEY")
		default_headers = {}
		if APIM_SUBSCRIPTION_KEY != None:
			# only set this if the APIM API requires a subscription...
			default_headers["Ocp-Apim-Subscription-Key"] = APIM_SUBSCRIPTION_KEY 

		# Set up authority and credentials for Azure authentication
		credential = ClientSecretCredential(
			tenant_id=os.getenv("AZURE_TENANT_ID"),
			client_id=os.getenv("AZURE_CLIENT_ID"),
			client_secret=os.getenv("AZURE_CLIENT_SECRET"),
			authority="https://login.microsoftonline.com",
		)


		# Get an authentication token using the provided credentials
		self.azure_access_token = get_bearer_token_provider(credential,"https://cognitiveservices.azure.com/.default")

		# self.azure_access_token = access_token.token
		self.default_headers = default_headers

	def _chat_bot(self):

		''' 
		:: Define azure chat model ::

		'''

		self.azure_chat = AzureChatOpenAI(
			azure_deployment=os.getenv("DEPLOYMENT_ID"),
			azure_ad_token_provider=self.azure_access_token,
			openai_api_type=self.openai_api_type,
			api_version=self.api_version,
			azure_endpoint=self.api_endpoint,
			default_headers=self.default_headers,
			temperature=self.temperature
		)

	def _embeddings_model(self):

		''' 
		:: Define azure embeddings model ::

		'''

		self.azure_embeddings_model = AzureOpenAIEmbeddings(
			azure_deployment=os.getenv("EMBEDDING_DEPLOYMENT_ID"),
			azure_ad_token_provider=self.azure_access_token,
			openai_api_type=self.openai_api_type,
			api_version=self.api_version,
			azure_endpoint=self.api_endpoint,
			default_headers=self.default_headers,
			check_embedding_ctx_length=False
		)

	def _setup(self):

		self._authenticate()
		self._chat_bot()
		self._embeddings_model()