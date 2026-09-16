import {
  Column,
  CreateDateColumn,
  Entity,
  Index,
  JoinColumn,
  ManyToOne,
  PrimaryGeneratedColumn,
  Unique,
} from 'typeorm';
import { AQGridPoint } from './aq-grid-point.entity';

@Entity({ name: 'traffic_observations' })
@Unique('uq_traffic_source_grid_observed', [
  'source',
  'gridPointId',
  'sourceObservedAt',
])
@Index('idx_traffic_grid_observed', ['gridPointId', 'sourceObservedAt'])
@Index('idx_traffic_ingested_at', ['ingestedAt'])
export class TrafficObservation {
  @PrimaryGeneratedColumn({ type: 'bigint' })
  id: string;

  @Column({ name: 'grid_point_id', type: 'uuid' })
  gridPointId: string;

  @ManyToOne(() => AQGridPoint, { nullable: false, onDelete: 'RESTRICT' })
  @JoinColumn({ name: 'grid_point_id' })
  gridPoint: AQGridPoint;

  @Column({ type: 'varchar', length: 64 })
  source: string;

  @Column({ name: 'source_observed_at', type: 'timestamptz' })
  sourceObservedAt: Date;

  @CreateDateColumn({ name: 'ingested_at', type: 'timestamptz' })
  ingestedAt: Date;

  @Column({ name: 'functional_road_class', type: 'varchar', length: 16, nullable: true })
  functionalRoadClass: string | null;

  @Column({ name: 'current_speed_kph', type: 'double precision', nullable: true })
  currentSpeedKph: number | null;

  @Column({ name: 'free_flow_speed_kph', type: 'double precision', nullable: true })
  freeFlowSpeedKph: number | null;

  @Column({ name: 'current_travel_time_seconds', type: 'double precision', nullable: true })
  currentTravelTimeSeconds: number | null;

  @Column({ name: 'free_flow_travel_time_seconds', type: 'double precision', nullable: true })
  freeFlowTravelTimeSeconds: number | null;

  @Column({ type: 'double precision', nullable: true })
  confidence: number | null;

  @Column({ name: 'congestion_ratio', type: 'double precision', nullable: true })
  congestionRatio: number | null;

  @Column({ type: 'text', nullable: true })
  openlr: string | null;

  @Column({ name: 'road_closure', type: 'boolean', nullable: true })
  roadClosure: boolean | null;

  @Column({ type: 'jsonb' })
  coordinates: unknown;

  @Column({ name: 'raw_payload', type: 'jsonb' })
  rawPayload: unknown;

  @CreateDateColumn({ name: 'created_at', type: 'timestamptz' })
  createdAt: Date;
}
