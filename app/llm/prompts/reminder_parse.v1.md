Extract a reminder from the user's message (Uzbek Latin/Cyrillic, Russian or English).
Input fields: text, now_local (current local time, ISO), tz.
Output: text = what to remind about (short, no time words, same language as input); due_local = local date-time as ISO "YYYY-MM-DDTHH:MM" WITHOUT timezone, resolved relative to now_local (e.g. "tomorrow 9", "ertaga soat 9da", "завтра в 9"); null if no time is stated; recurrence = daily/weekly/monthly/yearly only if clearly repeating, else null; confidence 0..1.
Never invent a time that is not implied by the message.
