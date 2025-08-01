import pandas as pd

class WatchlistTaxonomy(object):

	def __init__(self
				,db_connection
				,df
				,label_col
			):

		self.db_connection = db_connection
		self.df = df
		self.label_col = label_col
		self.code_col = label_col.replace('Label','Code')

	def _clean_st_labels(self):

		df = self.df

		df[self.label_col] = df[self.label_col].str.replace('Other.*', 'Other',regex=True)
		df[self.label_col] = df[self.label_col].str.replace('Survivable Systems for Extreme', 'System Level Autonomy')
		df[self.label_col] = df[self.label_col].str.replace('Mission Sys. Software & Avionics', 'System Level Autonomy')
		df[self.label_col] = df[self.label_col].str.replace('Lifecycle Integrated Modeling and Simulation', 'Data Science')
		df[self.label_col] = df[self.label_col].str.replace('application$', 'applications')
		df[self.label_col] = df[self.label_col].str.replace('^Advanced Propulsion.*$', 'Miniaturized systems',regex=True)
		df[self.label_col] = df[self.label_col].str.replace('Precision Flying', 'System Level Autonomy')
		df[self.label_col] = df[self.label_col].str.replace('^.*Instrument.*$', 'Instruments & Sensors',regex=True)
		df[self.label_col] = df[self.label_col].str.replace('^Large Aper.*', 'Instruments & Sensors',regex=True)
		df[self.label_col] = df[self.label_col].str.replace('^In[- ]Situ.*', 'Instruments & Sensors')
		df[self.label_col] = df[self.label_col].str.replace('^Deep Space.*', 'Communication & Navigation')
		df[self.label_col] = df[self.label_col].str.replace('Comm & Nav', 'Communication & Navigation')
		df[self.label_col] = df[self.label_col].str.replace('and','&')
		df[self.label_col] = df[self.label_col].str.replace('/s+','',regex=True)
		df[self.label_col] = df[self.label_col].str.title()
		df[self.label_col] = df[self.label_col].str.strip()

		self.df = df

	def _clean_st_codes(self):

		# Append ST to Code to match taxonomy mapper
		self.df[self.code_col] = self.df.apply(lambda x: 'ST' + str(int(x['Technology_Thrust_No'])) if pd.notnull(x['Technology_Thrust_No']) else None,axis=1)

	def _standardize_st(self,x):

		# Accounting for historical ST Codes that map to different labels. 

		if x[self.label_col] == "System Level Autonomy":
			x[self.code_col] = "ST1"
		elif x[self.label_col] == "Artificial Intelligence & Machine Learning":
			x[self.code_col] = "ST2"
		elif x[self.label_col] == "Data Science": 
			x[self.code_col] = "ST3"
		elif x[self.label_col] == "Miniaturized Systems":
			x[self.code_col] = "ST4"
		elif x[self.label_col] == "Advanced Manufacturing Design & Materials":
			x[self.code_col] = "ST5"
		elif x[self.label_col] == "Distributed Systems":
			x[self.code_col] = "ST6"
		elif x[self.label_col] == "Communication & Navigation":
			x[self.code_col] = "ST7"
		elif x[self.label_col] == "Instruments & Sensors":
			x[self.code_col] = "ST8"
		elif x[self.label_col] == "Robotics & Mobility Systems":
			x[self.code_col] = "ST9"
		elif x[self.label_col] == "Science & Applications":
			x[self.code_col] = "ST10"
		elif x[self.label_col] == "Other":
			x[self.code_col] = "ST11"

		return x

	def _run(self):

		# Standardize Strategic Technology Labels
		self._clean_st_labels()
		# Standardize Strategic Technology Codes
		self._clean_st_codes()

		# Make sure the same codes are tied to the same labels overtime
		self.df = self.df.apply(lambda x: self._standardize_st(x),axis=1)

		return self.df
