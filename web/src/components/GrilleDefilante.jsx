import { useEffect, useRef, useState } from 'react';

// Grille large avec sa barre de défilement horizontale EN HAUT (et non en
// bas, où elle est hors de vue sur un long tableau). La barre du bas est
// masquée ; les deux défilements restent synchronisés. `hauteurMax` : la
// grille défile aussi verticalement, avec l'en-tête fixe.
export default function GrilleDefilante({ children, hauteurMax, className = '' }) {
  const haut = useRef(null);
  const grille = useRef(null);
  const [largeur, setLargeur] = useState(0);
  const [deborde, setDeborde] = useState(false);

  useEffect(() => {
    const g = grille.current;
    if (!g) return undefined;
    const maj = () => {
      setLargeur(g.scrollWidth);
      setDeborde(g.scrollWidth > g.clientWidth + 1);
    };
    maj();
    const obs = new ResizeObserver(maj);
    obs.observe(g);
    if (g.firstElementChild) obs.observe(g.firstElementChild);
    return () => obs.disconnect();
  }, [children]);

  useEffect(() => {
    const h = haut.current;
    const g = grille.current;
    if (!h || !g) return undefined;
    let source = null;
    const depuisHaut = () => {
      if (source === 'grille') { source = null; return; }
      source = 'haut';
      g.scrollLeft = h.scrollLeft;
    };
    const depuisGrille = () => {
      if (source === 'haut') { source = null; return; }
      source = 'grille';
      h.scrollLeft = g.scrollLeft;
    };
    h.addEventListener('scroll', depuisHaut);
    g.addEventListener('scroll', depuisGrille);
    return () => {
      h.removeEventListener('scroll', depuisHaut);
      g.removeEventListener('scroll', depuisGrille);
    };
  }, []);

  return (
    <div className={`grille-defilante ${className}`}>
      <div ref={haut} className="grille-defilante-haut" style={{ display: deborde ? 'block' : 'none' }} aria-hidden="true">
        <div style={{ width: largeur, height: 1 }} />
      </div>
      <div ref={grille} className={`grille-defilante-corps${deborde ? ' deborde' : ''}`} style={hauteurMax ? { maxHeight: hauteurMax } : undefined}>
        {children}
      </div>
    </div>
  );
}
