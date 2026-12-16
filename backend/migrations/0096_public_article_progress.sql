-- Public article read marks are separate from retired course/catalogue rows.
ALTER TABLE learning_preferences ADD COLUMN public_articles_json TEXT NOT NULL DEFAULT '{}' CHECK(json_valid(public_articles_json) AND json_type(public_articles_json)='object');
