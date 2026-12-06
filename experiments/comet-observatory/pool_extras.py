"""Extra carousel models from privately extracted SMG discs.

Each entry names its model and animation explicitly: archive ordering must never
select a disappearance animation, colour cycle or closed eyes accidentally.
"""
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Attachment:
    archive: Path
    joint: str
    bck: str | None = None
    colour_frame: int | None = None


@dataclass(frozen=True)
class Entry:
    archive: Path
    name: str
    bck: str | None = None
    brk: str | None = None
    colour_frame: int | None = None
    open_eyes: bool = False
    bva: str | None = None
    attachments: tuple[Attachment, ...] = ()

    @property
    def stem(self):
        return 'Mini' + self.name

    def read_bytes(self):
        return self.archive.read_bytes()

    def __str__(self):
        return f'{self.name} ({self.archive.name})'


def entries(root, validate=True):
    base = Path(root) / 'inputs/scroll-extras'
    def entry(game, archive, name, **options):
        return Entry(base / game / 'DATA/files/ObjectData' / (archive + '.arc'), name, **options)
    def held(game, archive, poses=(None, None), colours=(None, None)):
        path = base / game / 'DATA/files/ObjectData' / (archive + '.arc')
        return tuple(Attachment(path, 'StarPiece' + side, pose, colour)
                     for side, pose, colour in zip(('L', 'R'), poses, colours))
    result = [entry('smg2', 'Tico', 'Luma' + name, bck='Wait.bck',
                    brk='ColorChange.brk', colour_frame=i)
              for i, name in enumerate(('Yellow', 'Blue', 'Green', 'Red', 'Pink', 'Peach', 'Orange'))]
    result += [entry('smg2', 'FileSelectData' + archive, name + 'Head', open_eyes=True)
               for archive, name in (('Mario','Mario'), ('Luigi','Luigi'), ('Peach','Peach'),
                                      ('Kinopio','Toad'), ('Yoshi','Yoshi'), ('Rosetta','Rosalina'))]
    result += [entry('smg1', 'TeresaMario', 'BooMario', bck='wait.bck'),
               entry('smg1', 'TeresaLuigi', 'BooLuigi', bck='wait.bck'),
               entry('smg2', 'TicoBaby', 'BabyLuma'),
               entry('smg2', 'TicoBig', 'LargeLuma', bck='Wait.bck'),
               entry('smg1', 'TicoJii', 'ElderLuma', bck='wait.bck'),
               entry('smg2', 'TicoShop', 'ShopLuma', bck='Wait.bck', brk='Normal.brk', colour_frame=0, bva='Big2.bva'),
               entry('smg1', 'TicoComet', 'CometLuma', bck='wait.bck', bva='big2.bva',
                     attachments=held('smg1', 'TicoCometGoodsStar', ('leftrotate.bck', 'rightrotate.bck'))),
               entry('smg1', 'TicoFat', 'HungryLuma', bck='wait.bck', bva='big2.bva',
                     attachments=held('smg1', 'TicoFatGoodsStarPiece',
                                      ('ticofatgoodsstarpiece.bck',)*2, (0, 100))),
               entry('smg2', 'MiniTicoMaster', 'MiniLumaMaster', bck='MiniTicoMaster.bck'),
               entry('smg2', 'SupportTico', 'SupportLuma', bck='Wait.bck'),
               entry('smg2', 'StrayTico', 'StrayLuma', bck='Wait.bck'),
               entry('smg2', 'MiniPlayerRocket', 'StarshipMario')]
    dependencies = {x.archive for x in result} | {a.archive for x in result for a in x.attachments}
    missing = [str(path) for path in sorted(dependencies) if not path.is_file()]
    if validate and missing:
        raise FileNotFoundError('Extract the extra carousel archives first: ' + ', '.join(missing))
    return result
