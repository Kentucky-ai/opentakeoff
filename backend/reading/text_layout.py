"""Separate distant column fragments without changing stored observations."""


def word_runs(words, page_width, page_height):
    if not words or any(w.get('rot', 0) not in (0, 180) for w in words):
        return [words] if words else []
    ordered = sorted(words, key=lambda w: w['bbox'][0])
    runs = [[]]
    for word in ordered:
        if runs[-1]:
            previous = runs[-1][-1]
            height = max(previous['bbox'][3]-previous['bbox'][1], word['bbox'][3]-word['bbox'][1])
            # Compare physical distances, not normalized x versus normalized y.
            gap = (word['bbox'][0]-previous['bbox'][2])*page_width
            if gap > max(6, height*page_height*2.5):
                runs.append([])
        runs[-1].append(word)
    return runs
