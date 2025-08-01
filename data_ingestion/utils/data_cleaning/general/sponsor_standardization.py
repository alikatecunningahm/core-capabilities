import pandas as pd
import logging
import re

def standardize_sponsors(x,sponsor_name=None,sponsor_type=None,program_office=None):

	'''
	Ensure that sponsors are labeled in a consistent way across all sources
	If sponsor name and sponsor type are None, default to JPL OCSCT (for CIF, CAP or other static excel files)

	:param x: pandas df
	:param sponsor_name: name of sponsor column in df
	:param sponsor_type: name sponsor category column in df
	:returns: pandas df with sponsor full / sponsor short columns included
	'''

	def clean(col):

		# Remove excess spaces
		col = re.sub('\s+',' ', col)
		# Strip
		col = col.strip()
		# Lowercase
		col = col.lower()

		return col


	if sponsor_name and sponsor_type:

		x[sponsor_name] = clean(x[sponsor_name])

		if (re.search('offices?(?: of)?(?: the)? chief scientist(?: and)? chief technologist|ocsct',x[sponsor_name])) and (x[sponsor_type] == 'jpl_internal'):
			x['sponsor_full'] = "JPL Offices Of the Chief Scientist and Chief Technologist"
			x['sponsor_short'] = "JPL OCSCT"
		elif (re.search('science mission dir.+|smd',x[sponsor_name])) and (x[sponsor_type]=='nasa'):
			x['sponsor_full'] = "NASA Science Mission Directorate"
			x['sponsor_short'] = "NASA SMD"
		elif (re.search('space tech.+ mission dir.+|stmd',x[sponsor_name])) and (x[sponsor_type]=='nasa'):
			x['sponsor_full'] = "NASA Space Technology Mission Directorate"
			x['sponsor_short'] = "NASA STMD"
		elif (re.search('earth science tech.+ off.+|esto',x[sponsor_name])) and (x[sponsor_type]=='nasa'):
			x['sponsor_full'] = "NASA Earth Science Technology Office"
			x['sponsor_short'] = "NASA ESTO"
		elif (re.search('headquarter|hq',x[sponsor_name])) and (x[sponsor_type]=='nasa'):
			x['sponsor_full'] = "NASA Headquarters"
			x['sponsor_short'] = "NASA HQ"
		elif (re.search('human exploration(?: and)? operations? mission dire*|heomd',x[sponsor_name])) and (x[sponsor_type]=='nasa'):
			x['sponsor_full'] = "NASA Human Exploration and Operations Mission Directorate"
			x['sponsor_short'] = "NASA HEOMD"
		elif (re.search('space technology office|sto',x[sponsor_name])) and (x[sponsor_type]=='jpl_internal'):
			x['sponsor_full'] = "JPL Space Technology Office"
			x['sponsor_short'] = "JPL STO"
		elif (re.search('engineering and science dire*|esd',x[sponsor_name])) and (x[sponsor_type]=='jpl_internal'):
			x['sponsor_full'] = "JPL Engineering and Science Directorate"
			x['sponsor_short'] = "JPL ESD"
		else:
			x['sponsor_full'] = x[sponsor_name]
			x['sponsor_short'] = ""

	if program_office:

		x[program_office] = clean(x[program_office])
		x[sponsor_type] = clean(x[sponsor_type])

		if (x[program_office] in ['cap','jroc','pdrdf','surp']) or ((x[program_office]=='rtd') and (x[sponsor_type]=='jpl_internal')):
			x['sponsor_full'] = "JPL Offices of the Chief Scientist and Chief Technologist"
			x['sponsor_short'] = "JPL OCSCT"
		elif x[program_office] == 'cif':

			x['sponsor_full'] = "NASA Science Mission Directorate"
			x['sponsor_short'] = "NASA SMD"

		x[program_office] = x[program_office].upper()

	x['sponsor_full'] = x['sponsor_full'].upper()

	return x
	