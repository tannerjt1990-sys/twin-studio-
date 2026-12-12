"""Apply vocal EQ and compression with an independently installed CPU DASP runtime."""
import sys


def main(source: str, output: str, presence_db: str, ratio: str) -> None:
    import soundfile
    import torch
    from dasp_pytorch.functional import compressor, parametric_eq

    torch.set_num_threads(2)
    samples, rate = soundfile.read(source, dtype="float32", always_2d=True)
    audio = torch.from_numpy(samples.T.copy()).unsqueeze(0)

    def parameter(value):
        return torch.tensor([float(value)], dtype=audio.dtype)

    # The lead's presence band is the only EQ band with nonzero gain.
    bands = [(0, 75), (0, 300), (presence_db, 3300), (0, 5500), (0, 8500), (0, 12000)]
    eq = [parameter(value) for gain, frequency in bands for value in (gain, frequency, 1)]
    dynamics = [parameter(value) for value in (-20.9, ratio, 12, 120, 6, 4.08)]
    with torch.no_grad():
        shaped = parametric_eq(audio, rate, *eq)
        rendered = compressor(shaped, rate, *dynamics)
    if not torch.isfinite(rendered).all():
        raise ValueError("DASP returned invalid audio.")
    soundfile.write(output, rendered[0].T.numpy(), rate, subtype="FLOAT")


if __name__ == "__main__":
    main(*sys.argv[1:])
