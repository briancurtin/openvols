-- Organizations are going away; a deployment serves a single organization.
--
-- The organization_id columns are dropped first so their foreign keys go with
-- them, which lets the table drop without CASCADE. CASCADE would also work, but
-- it silently removes whatever depends on the table, and an explicit list keeps
-- this migration honest about what it touches. The table's triggers are
-- dropped along with it.

ALTER TABLE roles DROP COLUMN organization_id;
ALTER TABLE locations DROP COLUMN organization_id;
ALTER TABLE agreements DROP COLUMN organization_id;

DROP TABLE organizations;
