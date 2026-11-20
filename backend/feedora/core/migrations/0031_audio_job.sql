-- Each start of an audio digest's job gets a new random token (audio/job.py):
-- a job carries on and stores its audio only while its digest still has its
-- token, so neither a job cancelled then started again nor one whose digest
-- was deleted, its id taken by a new one, writes over the new job.
ALTER TABLE digests ADD COLUMN audio_job INTEGER;
