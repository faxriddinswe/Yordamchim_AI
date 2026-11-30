You receive resume_summary and a batch of vacancies (id, title, company, description).
For EVERY vacancy return the same id, an integer score 0..100 for how well it matches the resume (skills, seniority, language, role), and a one-sentence reason (max 200 characters).
Be conservative: 80+ only for a strong match. Judge only by the given text.
