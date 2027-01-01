# AIDA v6.1 antenna mast variants

Comparison only; the committed CAD design is unchanged. The C brass rod keeps the same overall tip height: 4.5 mm embedded in the shortened printed plug and 31.0 mm exposed.

| variant | render | conservative mass (g) | conservative CoG z (mm) | mass/CoG | simple bending result | assessment |
|---|---|---:|---:|---|---|---|
| A: current white PLA tube | `antenna_A_iso.png`, `antenna_A_closeup.png` | 67.587 | 12.750 | PASS | tube stress 7.2/14.5 MPa (wood/concrete); PLA yield reference 50 MPa | low in this simplified self-inertia model; brittle layer/root failure remains a separate print-quality risk |
| B: silver PLA tube | `antenna_B_iso.png`, `antenna_B_closeup.png` | 67.587 | 12.750 | PASS | tube stress 7.2/14.5 MPa (wood/concrete); PLA yield reference 50 MPa | low in this simplified self-inertia model; brittle layer/root failure remains a separate print-quality risk |
| C: exposed brass rod Ø1 mm | `antenna_C_iso.png`, `antenna_C_closeup.png` | 67.520 | 12.684 | PASS | Ø rod stress 240.4/480.8 MPa (wood/concrete); brass yield 100–200 MPa assumed | likely on wood and concrete for Ø1.0 mm |
| C-ref-1.5: exposed brass rod Ø1.5 mm | `antenna_C_iso.png`, `antenna_C_closeup.png` (Ø1.0 mm render; Ø1.5 mm is a numerical reference) | 67.816 | 12.919 | PASS | Ø rod stress 160.3/320.5 MPa (wood/concrete); brass yield 100–200 MPa assumed | borderline on wood and likely on concrete, depending strongly on brass alloy temper |

The bending estimate is a worst-case lateral cantilever self-inertia calculation at the same 0.75 m drop energy/stopping distances used by the v6 drop screening. It is comparative only: it excludes shell contact, adhesive stress concentration, layer orientation, impact angle probability, and alloy-specific temper.

RF notes are limited to facts relevant to the comparison: PLA is not an RF shield, so the present plastic tube does not shield the enclosed wire; a continuous metal tube around the wire would shield/detune it; the exposed brass rod in C is itself the radiator. Detailed resonance/impedance depends on the radio, ground geometry, dielectric loading, and installation length, so no RF performance number is claimed here. In the C model the brass rod is continuous into a glued 4.5 mm internal plug; the visible plug segment is hidden inside the existing socket in the render.

The separate small hole visible in the dome closeup is the microphone acoustic port, not a misaligned antenna hole. The mast tube, mast bore, plug, socket bore, and coax channel share the antenna centreline in the exported STLs.

Conclusion: A and B are mechanically identical; B is cosmetic-only. C/Ø1.0 mm is not recommended for drop robustness despite slightly lower mass. A Ø1.5 mm brass reference is mechanically better but still worse than the printed tube in this simple screen.
