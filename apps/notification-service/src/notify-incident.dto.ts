import { IsIn, IsOptional, IsString, IsUUID, MaxLength } from 'class-validator';

export class NotifyIncidentDto {
  @IsUUID()
  userId: string;

  @IsIn(['pending', 'verified', 'in_progress', 'resolved', 'rejected'])
  status: string;

  @IsOptional()
  @IsString()
  @MaxLength(2000)
  description?: string;
}
