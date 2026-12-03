import { Header } from "@cloudscape-design/components";
import type { ReactNode } from "react";
import { formatNumber } from "../lib/formatNumber";
import type { AssemblyPose, Vec3 } from "../manifest/parseManifest";
import { PART_TOKENS } from "../scene/partTokens";

function vector(value: Vec3): string {
  return `(${value.map(formatNumber).join(", ")})`;
}

function Panel({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="pose-panel" data-panel={title}>
      <Header variant="h2">{title}</Header>
      {children}
    </section>
  );
}

function Fact({ name, children }: { name: string; children: ReactNode }) {
  return (
    <>
      <dt>{name}</dt>
      <dd>{children}</dd>
    </>
  );
}

/** What each part is, read from the names the manifest holds. No number is computed here. */
function roles(assembly: AssemblyPose, part: string): string[] {
  const { joint, deviation, requirement } = assembly;
  const found: string[] = [];
  if (part === joint.movingPart) found.push(`moving part of joint ${joint.id}`);
  if (part === joint.fixedPart) found.push(`fixed part of joint ${joint.id}`);
  if (part === deviation.part) found.push(`moves with deviation ${deviation.id}`);
  const position = requirement.parts.indexOf(part);
  if (position >= 0) found.push(`requirement part ${position + 1}`);
  return found;
}

export function AssemblyPanels({
  assembly,
  parts,
}: {
  assembly: AssemblyPose;
  parts: string[];
}) {
  const { joint, deviation, requirement, measurement } = assembly;
  const [first, second] = requirement.parts;
  const witnesses = measurement.witnessPointsMm;
  return (
    <div className="pose-panels">
      <Panel title="Parts">
        <ul className="part-list">
          {parts.map((part, index) => (
            <li key={part}>
              <span
                className="part-swatch"
                data-swatch={PART_TOKENS[index % PART_TOKENS.length]}
                style={{ background: `var(${PART_TOKENS[index % PART_TOKENS.length]})` }}
              />
              <code>{part}</code> <span>{roles(assembly, part).join(", ")}</span>
            </li>
          ))}
        </ul>
        <p className="panel-note">Source: {assembly.source}</p>
      </Panel>
      <Panel title="Joint coordinate">
        <dl className="facts">
          <Fact name="joint">
            {joint.id}, {joint.type}
          </Fact>
          <Fact name="q">
            {formatNumber(joint.q)} {joint.unit}
          </Fact>
          <Fact name="range">
            {formatNumber(joint.range[0])} to {formatNumber(joint.range[1])} {joint.unit}
          </Fact>
          <Fact name="axis">
            {vector(joint.axis)} through {vector(joint.originMm)} mm
          </Fact>
          <Fact name={`deviation ${deviation.id}`}>
            {formatNumber(deviation.deltaMm)} mm along {vector(deviation.direction)}, range{" "}
            {formatNumber(deviation.rangeMm[0])} to {formatNumber(deviation.rangeMm[1])} mm
          </Fact>
        </dl>
      </Panel>
      <Panel title="Measured gap">
        <dl className="facts">
          <Fact name={`gap between ${first} and ${second}`}>
            {formatNumber(measurement.distanceMm)} mm
          </Fact>
          <Fact name={`requirement ${requirement.id}`}>
            {requirement.type}, {formatNumber(requirement.minimumMm)} mm
          </Fact>
          {witnesses ? (
            <>
              <Fact name={`witness on ${first}`}>{vector(witnesses.first)} mm</Fact>
              <Fact name={`witness on ${second}`}>{vector(witnesses.second)} mm</Fact>
            </>
          ) : (
            <Fact name="witness points">none</Fact>
          )}
        </dl>
        {measurement.overlap && (
          <p className="panel-note">
            The parts touch or overlap: the gap is 0 mm and no gap marker is drawn.
          </p>
        )}
        <p className="panel-note">
          The gap is the kernel minimum distance at this pose only. The viewer draws it as exported and
          computes no verdict.
        </p>
      </Panel>
    </div>
  );
}
