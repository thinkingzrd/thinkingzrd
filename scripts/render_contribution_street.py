import argparse
import re
from datetime import date, timedelta
from html.parser import HTMLParser
from pathlib import Path
from urllib.request import Request, urlopen
from uuid import uuid4

from PIL import Image, ImageDraw, ImageFont


IMAGE_DIR = Path(__file__).resolve().parents[1] / 'image'
SOURCE = IMAGE_DIR / 'rainy-night-orange-tabby-16s.gif'
OUTPUT = IMAGE_DIR / 'rainy-night-orange-tabby-contributions.webp'
BUILDINGS = (
    (4, 43, '#171f3a'), (44, 84, '#192341'), (85, 125, '#151e37'),
    (126, 169, '#192442'), (170, 213, '#151f3c'), (214, 254, '#1c2948'),
)
WINDOW_COLORS = (
    ((36, 47, 74), (29, 38, 63)),
    ((128, 88, 67), (102, 64, 59)),
    ((181, 112, 61), (141, 83, 53)),
    ((237, 163, 83), (192, 111, 58)),
    ((255, 219, 141), (239, 155, 71)),
)
FADE_COLOR = (14, 20, 41)
MONTH_AXIS_HEIGHT = 24
MONTH_LABELS = ('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec')


class ContributionCalendar(HTMLParser):
    def __init__(self):
        super().__init__()
        self.levels = {}

    def handle_starttag(self, tag, attrs):
        if tag != 'td':
            return
        attrs = dict(attrs)
        if 'ContributionCalendar-day' not in (attrs.get('class') or '').split():
            return
        if 'data-date' in attrs and 'data-level' in attrs:
            day = date.fromisoformat(attrs['data-date'])
            level = int(attrs['data-level'])
            if not 0 <= level < len(WINDOW_COLORS) or day in self.levels:
                raise ValueError(f'Unexpected GitHub contribution cell for {day}')
            self.levels[day] = level


def contribution_weeks(html, as_of):
    calendar = ContributionCalendar()
    calendar.feed(html)
    calendar.close()
    # GitHub starts each contribution column on Sunday.
    sunday = as_of - timedelta(days=(as_of.weekday() + 1) % 7)
    first_day = sunday - timedelta(weeks=len(BUILDINGS) - 1)
    weeks = []
    for week in range(len(BUILDINGS)):
        dates = [first_day + timedelta(days=7 * week + weekday) for weekday in range(7)]
        # The public calendar can still be on yesterday when Hong Kong has passed midnight.
        missing = [day.isoformat() for day in dates if day < as_of and day not in calendar.levels]
        if missing:
            raise ValueError(f'GitHub calendar is missing dates: {", ".join(missing)}')
        weeks.append([calendar.levels.get(day) if day <= as_of else None for day in dates])
    return first_day, weeks


def draw_street(draw, weeks, time):
    for (left, right, color), levels in zip(BUILDINGS, weeks):
        x0, x1 = left * 3, (right + 1) * 3 - 1
        draw.rectangle((x0, 165, x1, 257), fill=color)
        draw.line((x0 + 1, 166, x1 - 2, 166), fill='#354260')
        draw.line((x0 + 1, 168, x0 + 1, 257), fill='#283653')
        draw.line((x1 - 1, 167, x1 - 1, 257), fill='#111832')
        crossed_at = (left + 15) / 3
        for row, level in enumerate(levels):
            y = 174 + row * 12
            center = (x0 + x1) // 2
            draw.rectangle((center - 20, y - 1, center + 20, y + 7), fill='#11182d')
            draw.line((x0 + 6, y + 8, x1 - 6, y + 8), fill='#26324f')
            progress = min(1, max(0, (time - crossed_at - (6 - row) * 1.25) / 2.5))
            dark = WINDOW_COLORS[0] if level is not None else ((27, 36, 61),) * 2
            bright = WINDOW_COLORS[level or 0] if level is not None else dark
            colors = [tuple(round(a + (b - a) * progress) for a, b in zip(start, end))
                      for start, end in zip(dark, bright)]
            for pane in range(3):
                x = center - 18 + 13 * pane
                draw.rectangle((x, y, x + 10, y + 5), fill=colors[0])
                draw.line((x, y + 4, x + 10, y + 4), fill=colors[1])
                draw.line((x, y + 5, x + 10, y + 5), fill=colors[1])


def add_month_axis(street_size, first_day, as_of):
    axis = Image.new('RGB', (street_size[0], street_size[1] + MONTH_AXIS_HEIGHT), FADE_COLOR)
    draw = ImageDraw.Draw(axis)
    font = ImageFont.load_default(size=14)
    for offset in range((as_of - first_day).days + 1):
        day = first_day + timedelta(days=offset)
        if offset == 0 or day.day == 1:
            left, _, _ = BUILDINGS[offset // 7]
            x = left * 3 + 4
            draw.line((x, street_size[1], x, street_size[1] + 4), fill='#697a99')
            draw.text((x, street_size[1] + 6), MONTH_LABELS[day.month - 1], fill='#d0daed', font=font)
    return axis


def render(weeks, first_day, as_of, output):
    if output.suffix.lower() not in ('.gif', '.webp'):
        raise ValueError('Output filename must end in .gif or .webp')
    is_webp = output.suffix.lower() == '.webp'
    frames, delays = [], []
    with Image.open(SOURCE) as source:
        grid_size = (source.width // 2, source.height // 2)
        assert grid_size == (900, 258)
        axis = add_month_axis(grid_size, first_day, as_of)
        output_size = (axis.width * 2, axis.height * 2)
        for index in range(source.n_frames):
            source.seek(index)
            delays.append(source.info['duration'])
            time = index * 119 / (source.n_frames - 1)
            frame = source.convert('RGB').resize(grid_size, Image.Resampling.NEAREST)
            street = frame.copy()
            draw_street(ImageDraw.Draw(street), weeks, time)
            opacity = min(1, time / 4, (119 - time) / 8)
            if opacity < 1:
                street = Image.blend(Image.new('RGB', grid_size, FADE_COLOR), street, opacity)
            for left, right, _ in BUILDINGS:
                bounds = (left * 3, 165, (right + 1) * 3, grid_size[1])
                frame.paste(street.crop(bounds), bounds[:2])
            frame_with_axis = axis.copy()
            frame_with_axis.paste(frame)
            if not is_webp:
                frame_with_axis = frame_with_axis.quantize(colors=160, dither=Image.Dither.NONE)
            frames.append(frame_with_axis.resize(output_size, Image.Resampling.NEAREST))
    # A sibling file inherits the destination folder's Windows access rules.
    pending = output.with_name(f'.{output.name}.{uuid4().hex}.tmp')
    pending_file = pending.open('xb')
    try:
        image_format = 'WEBP' if is_webp else 'GIF'
        options = {'lossless': True, 'method': 2} if is_webp else {'optimize': True, 'disposal': 1}
        with pending_file:
            frames[0].save(pending_file, format=image_format, save_all=True,
                           append_images=frames[1:], duration=delays, loop=0, **options)
        with Image.open(pending) as rendered:
            duration = 0
            for index in range(rendered.n_frames):
                rendered.seek(index)
                rendered.load()
                duration += rendered.info['duration']
            if rendered.size != output_size or rendered.info['loop'] != 0 or duration != 16000:
                raise ValueError(f'Rendered animation must be {output_size} and loop every 16 seconds')
        pending.replace(output)
    finally:
        pending.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description='Render six weeks of GitHub contributions as a rainy street.')
    parser.add_argument('--login', default='thinkingzrd')
    parser.add_argument('--as-of', type=date.fromisoformat, default=date.today())
    parser.add_argument('--calendar-html', type=Path, help='Use a saved public GitHub contribution calendar response.')
    parser.add_argument('--output', type=Path, default=OUTPUT)
    args = parser.parse_args()
    if args.calendar_html:
        html = args.calendar_html.read_text(encoding='utf-8-sig')
    else:
        if not re.fullmatch(r'[a-zA-Z0-9-]+', args.login):
            parser.error('Invalid GitHub login')
        request = Request(f'https://github.com/users/{args.login}/contributions',
                          headers={'User-Agent': 'ContributionStreet/1.0'})
        with urlopen(request, timeout=20) as response:
            html = response.read().decode('utf-8')
    start, weeks = contribution_weeks(html, args.as_of)
    if weeks[-1][(args.as_of - start).days % 7] is None:
        print(f'GitHub calendar has not published {args.as_of} yet; its window stays dark.')
    render(weeks, start, args.as_of, args.output)
    active_days = [(start + timedelta(days=7 * week + weekday), level)
                   for week, levels in enumerate(weeks) for weekday, level in enumerate(levels) if level]
    print(f'{start} to {args.as_of}. Active days: {", ".join(f"{day} (level {level})" for day, level in active_days)}')


if __name__ == '__main__':
    main()
