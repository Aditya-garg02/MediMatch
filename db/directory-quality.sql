BEGIN;

-- Feedback text and listing IDs remain encrypted in the existing feedback table.
CREATE TABLE directory_issue_reviews (
    feedback_id uuid PRIMARY KEY REFERENCES feedback(id) ON DELETE CASCADE,
    status text NOT NULL CHECK (status IN ('open', 'resolved', 'dismissed')) DEFAULT 'open',
    reviewed_by uuid REFERENCES users(id) ON DELETE SET NULL,
    reviewed_at timestamptz
);
CREATE INDEX directory_issue_reviews_status ON directory_issue_reviews(status);
CREATE INDEX hospitals_lower_name_quality ON hospitals (lower(display_name)) WHERE is_published;

COMMIT;
