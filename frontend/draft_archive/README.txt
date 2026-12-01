This folder may hold legacy model-generated reference PDFs.

They are NOT officer-generated complaint drafts and must not be served
anonymously. Use serve_frontend.py (blocks /draft_archive/) or never place
sensitive PDFs here for public HTTP access.

Officer drafts belong in:
  secure_storage/officer_drafts/
and are retrieved only through the document gateway after verification.
