"""SQL stages shared by the strict rename tests."""

ADD = "ALTER TABLE account_user ADD COLUMN customer_note text"
COPY = "UPDATE account_user SET customer_note = note WHERE customer_note IS DISTINCT FROM note"
# Reads every note first and writes it back later, so it can put an old note over a newer one.
STALE_COPY = ("DO $$ DECLARE r record; BEGIN FOR r IN SELECT array_agg(id ORDER BY id) ids, "
              "array_agg(note ORDER BY id) notes FROM account_user LOOP "
              "FOR i IN 1..array_length(r.ids, 1) LOOP UPDATE account_user "
              "SET customer_note = r.notes[i] WHERE id = r.ids[i]; END LOOP; END LOOP; END $$")
