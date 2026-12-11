"""Reading ChatGPT and Claude data exports into one Markdown file of study chats; chat_export.py is the
command line.

loading   the export: a .zip, the folder it unzips to, or conversations.json, within size limits
formats   the ChatGPT and Claude formats read into Chat and Message, and picking chats by the filters
signals   where the student said they were stuck, or the assistant opened by correcting them
render    the Markdown file within --max-chars, and the --list rows
writing   writing the file without losing an old one to a failed run
text      excerpts, days and plurals shared by the modules above
"""
