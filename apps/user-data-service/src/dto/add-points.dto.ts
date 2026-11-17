import { Type } from 'class-transformer';
import { IsInt, Max, Min } from 'class-validator';

/** Largest award a single client request may claim. */
export const MAX_POINTS_PER_REQUEST = 50;

export class AddPointsDto {
  @Type(() => Number)
  @IsInt()
  @Min(1)
  @Max(MAX_POINTS_PER_REQUEST)
  points: number;
}
