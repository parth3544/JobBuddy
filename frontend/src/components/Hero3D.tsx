"use client";
/**
 * Hero3D — animated Three.js backdrop for the landing page.
 *
 * A slowly rotating particle sphere (cyan→violet) with a wireframe core and
 * mouse parallax. Raw three.js inside useEffect (no react-three-fiber) keeps
 * the dependency footprint to a single package and SSR-safe ("use client" +
 * everything happens after mount).
 */
import { useEffect, useRef } from "react";
import * as THREE from "three";

export function Hero3D() {
  const mountRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const mount = mountRef.current;
    if (!mount) return;

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(
      60, mount.clientWidth / mount.clientHeight, 0.1, 100
    );
    camera.position.z = 7;

    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.setSize(mount.clientWidth, mount.clientHeight);
    mount.appendChild(renderer.domElement);

    // ── Particle sphere: each point colored along an indigo→matcha gradient ──
    const COUNT = 2000;
    const positions = new Float32Array(COUNT * 3);
    const colors = new Float32Array(COUNT * 3);
    const indigo = new THREE.Color("#1F6B4F"); // fern
    const matcha = new THREE.Color("#E8A317"); // marigold
    for (let i = 0; i < COUNT; i++) {
      // Fibonacci sphere for even distribution
      const y = 1 - (i / (COUNT - 1)) * 2;
      const r = Math.sqrt(1 - y * y);
      const theta = i * 2.39996; // golden angle
      const R = 3.2 + (Math.random() - 0.5) * 0.35;
      positions[i * 3]     = Math.cos(theta) * r * R;
      positions[i * 3 + 1] = y * R;
      positions[i * 3 + 2] = Math.sin(theta) * r * R;
      const c = indigo.clone().lerp(matcha, (y + 1) / 2);
      colors[i * 3] = c.r; colors[i * 3 + 1] = c.g; colors[i * 3 + 2] = c.b;
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.BufferAttribute(positions, 3));
    geo.setAttribute("color", new THREE.BufferAttribute(colors, 3));
    const particles = new THREE.Points(
      geo,
      new THREE.PointsMaterial({
        size: 0.04, vertexColors: true, transparent: true, opacity: 0.55,
        depthWrite: false,
      })
    );
    scene.add(particles);

    // ── Wireframe core ──
    const core = new THREE.Mesh(
      new THREE.IcosahedronGeometry(1.45, 1),
      new THREE.MeshBasicMaterial({
        color: "#1F6B4F", wireframe: true, transparent: true, opacity: 0.14,
      })
    );
    scene.add(core);

    // ── Mouse parallax ──
    let targetX = 0, targetY = 0;
    const onMouse = (e: MouseEvent) => {
      targetX = (e.clientX / window.innerWidth - 0.5) * 0.6;
      targetY = (e.clientY / window.innerHeight - 0.5) * 0.4;
    };
    window.addEventListener("mousemove", onMouse);

    const onResize = () => {
      if (!mount) return;
      camera.aspect = mount.clientWidth / mount.clientHeight;
      camera.updateProjectionMatrix();
      renderer.setSize(mount.clientWidth, mount.clientHeight);
    };
    window.addEventListener("resize", onResize);

    let raf = 0;
    const clock = new THREE.Clock();
    const animate = () => {
      raf = requestAnimationFrame(animate);
      const t = clock.getElapsedTime();
      particles.rotation.y = t * 0.06;
      particles.rotation.x += (targetY - particles.rotation.x) * 0.03;
      core.rotation.y = -t * 0.1;
      core.rotation.z = t * 0.04;
      camera.position.x += (targetX * 2 - camera.position.x) * 0.04;
      camera.lookAt(0, 0, 0);
      renderer.render(scene, camera);
    };
    animate();

    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener("mousemove", onMouse);
      window.removeEventListener("resize", onResize);
      renderer.dispose();
      geo.dispose();
      core.geometry.dispose();
      (core.material as THREE.Material).dispose();
      (particles.material as THREE.Material).dispose();
      mount.removeChild(renderer.domElement);
    };
  }, []);

  return <div ref={mountRef} className="absolute inset-0 -z-10" aria-hidden="true" />;
}
