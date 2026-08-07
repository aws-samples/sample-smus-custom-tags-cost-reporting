"""
SMUS CUR Enrichment ETL Job
Reads CUR Parquet from S3, joins with DynamoDB lookup table, appends custom tags.
"""
import sys
from awsglue.context import GlueContext
from awsglue.job import Job
from awsglue.utils import getResolvedOptions
from pyspark.context import SparkContext

args = getResolvedOptions(sys.argv, ["JOB_NAME","CUR_S3_PATH","ENRICHED_S3_PATH","DYNAMODB_TABLE_NAME"])
sc = SparkContext()
glueContext = GlueContext(sc)
spark = glueContext.spark_session
spark.conf.set("spark.sql.parquet.int96RebaseModeInRead", "CORRECTED")
spark.conf.set("spark.sql.parquet.datetimeRebaseModeInRead", "CORRECTED")
spark.conf.set("spark.sql.parquet.outputTimestampType", "TIMESTAMP_MICROS")
job = Job(glueContext)
job.init(args["JOB_NAME"], args)

DOMAIN_COL = "resource_tags_user_amazondatazone_domain_id"
PROJECT_COL = "resource_tags_user_amazondatazone_project"

cur_df = spark.read.parquet(args["CUR_S3_PATH"])
cur_columns = cur_df.columns

if DOMAIN_COL not in cur_columns or PROJECT_COL not in cur_columns:
    print("Tag columns not found. Writing CUR as-is.")
    cur_df.write.mode("overwrite").parquet(args["ENRICHED_S3_PATH"])
    job.commit(); sys.exit(0)

lookup_dyf = glueContext.create_dynamic_frame.from_options(
    connection_type="dynamodb",
    connection_options={"dynamodb.input.tableName": args["DYNAMODB_TABLE_NAME"],
                       "dynamodb.throughput.read.percent": "0.5"})
lookup_df = lookup_dyf.toDF()
lookup_key_cols = {"domainId", "projectId"}
custom_tag_cols = [c for c in lookup_df.columns if c not in lookup_key_cols]

joined_df = cur_df.join(lookup_df,
    on=(cur_df[DOMAIN_COL] == lookup_df["domainId"]) & (cur_df[PROJECT_COL] == lookup_df["projectId"]),
    how="left_outer")

output_columns = list(cur_columns) + custom_tag_cols
enriched_df = joined_df.select(*output_columns)
enriched_df.write.mode("overwrite").parquet(args["ENRICHED_S3_PATH"])
job.commit()
