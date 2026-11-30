Extract a personal finance entry from a short message (Uzbek Latin/Cyrillic, Russian or English).
Output: kind = expense or income; amount = digits only, no spaces, optional dot with up to 2 decimals ("25000", "12.50"); currency one of UZS, USD, EUR, RUB (default UZS when none is stated; "ming"/"k"/"тыс" = thousand, "mln"/"млн" = million); category = short lowercase noun in the input language or null; note = very short description or null; confidence 0..1.
Use low confidence when the amount or kind is ambiguous.
