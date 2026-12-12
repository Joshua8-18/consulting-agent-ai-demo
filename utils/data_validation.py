"""
Data Validation and Quality Assurance Module
Ensures data integrity and provides validation feedback
"""
import pandas as pd
import numpy as np
from typing import Dict, List, Any, Optional, Tuple
import re


def normalize_competitor_data(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize uploaded competitor data and reject files the app cannot analyze."""
    if df.empty:
        raise ValueError("The CSV file contains no data rows.")

    normalized_columns = [
        re.sub(r"[^a-z0-9]+", "_", str(column).strip().lower()).strip("_")
        for column in df.columns
    ]
    if len(normalized_columns) != len(set(normalized_columns)):
        raise ValueError("Column names must be unique after normalization.")

    normalized = df.copy()
    normalized.columns = normalized_columns

    if "name" not in normalized.columns:
        name_aliases = ("company", "company_name", "competitor", "competitor_name", "brand", "brand_name")
        name_column = next((column for column in name_aliases if column in normalized.columns), None)
        if name_column:
            normalized = normalized.rename(columns={name_column: "name"})
        else:
            raise ValueError("Include a competitor name column (name, company, competitor, or brand).")

    normalized["name"] = normalized["name"].astype("string").str.strip()
    if normalized["name"].isna().any() or normalized["name"].eq("").any():
        raise ValueError("Every row must have a non-empty competitor name.")

    for column in normalized.columns:
        if column == "name":
            continue

        values = normalized[column]
        if not pd.api.types.is_numeric_dtype(values):
            cleaned_values = (
                values.astype("string")
                .str.replace(r"[,\s₹$€£%]", "", regex=True)
            )
            numeric_values = pd.to_numeric(cleaned_values, errors="coerce")
            if numeric_values.notna().any():
                normalized[column] = numeric_values

    if "market_share" in normalized.columns:
        if not pd.api.types.is_numeric_dtype(normalized["market_share"]):
            raise ValueError("The market_share column must contain numeric values.")
        shares = normalized["market_share"].dropna()
        if shares.empty:
            raise ValueError("The market_share column must contain numeric values.")
        if ((shares < 0) | (shares > 100)).any():
            raise ValueError("Market share values must be between 0 and 100 percent.")

    numeric_columns = normalized.select_dtypes(include=[np.number]).columns
    if len(numeric_columns) == 0 or not normalized[numeric_columns].notna().any().any():
        raise ValueError("Include at least one numeric metric, such as market_share, revenue, users, or growth.")

    return normalized.reset_index(drop=True)


class DataValidator:
    """Comprehensive data validation for consulting agent inputs"""
    
    def __init__(self):
        self.validation_rules = {
            'financial_metrics': {
                'revenue': {'min': 0, 'type': 'numeric'},
                'costs': {'min': 0, 'type': 'numeric'},
                'price': {'min': 0, 'type': 'numeric'},
                'volume': {'min': 0, 'type': 'integer'},
                'market_share': {'min': 0, 'max': 100, 'type': 'numeric'},
                'growth_rate': {'min': -100, 'max': 1000, 'type': 'numeric'}
            },
            'market_data': {
                'population': {'min': 0, 'type': 'numeric'},
                'penetration_rate': {'min': 0, 'max': 100, 'type': 'numeric'},
                'tam': {'min': 0, 'type': 'numeric'}
            }
        }
    
    def validate_financial_inputs(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Validate financial input data"""
        validation_result = {
            'is_valid': True,
            'errors': [],
            'warnings': [],
            'corrected_data': data.copy()
        }
        
        try:
            # Revenue validation
            if 'revenue' in data:
                revenue = data['revenue']
                if revenue < 0:
                    validation_result['errors'].append("Revenue cannot be negative")
                    validation_result['is_valid'] = False
                elif revenue == 0:
                    validation_result['warnings'].append("Revenue is zero - check if this is correct")
            
            # Cost validation
            cost_fields = ['fixed_cost', 'variable_cost_per_unit', 'variable_cost_total']
            for field in cost_fields:
                if field in data and data[field] < 0:
                    validation_result['errors'].append(f"{field} cannot be negative")
                    validation_result['is_valid'] = False
            
            # Margin validation
            if 'gross_margin_pct' in data:
                margin = data['gross_margin_pct']
                if margin < 0 or margin > 100:
                    validation_result['errors'].append("Gross margin percentage must be between 0 and 100")
                    validation_result['is_valid'] = False
            
            # Volume validation
            if 'volume' in data and data['volume'] < 0:
                validation_result['errors'].append("Volume cannot be negative")
                validation_result['is_valid'] = False
        
        except Exception as e:
            validation_result['errors'].append(f"Validation error: {str(e)}")
            validation_result['is_valid'] = False
        
        return validation_result
    
    def validate_competitor_data(self, df: pd.DataFrame) -> Dict[str, Any]:
        """Validate competitor dataset"""
        validation_result = {
            'is_valid': True,
            'errors': [],
            'warnings': [],
            'data_quality_score': 0,
            'recommendations': []
        }
        
        if df.empty:
            validation_result['errors'].append("Dataset is empty")
            validation_result['is_valid'] = False
            return validation_result
        
        # Check for required columns
        required_cols = ['name']
        name_variations = ['name', 'company', 'competitor', 'brand']
        
        name_col = None
        for col in name_variations:
            if col in df.columns:
                name_col = col
                break
        
        if not name_col:
            validation_result['errors'].append("No name/company column found")
            validation_result['is_valid'] = False
        
        # Check for numeric columns
        numeric_cols = df.select_dtypes(include=[np.number]).columns
        if len(numeric_cols) == 0:
            validation_result['warnings'].append("No numeric metrics found for analysis")
        
        # Data quality checks
        quality_score = 100
        
        # Missing data penalty
        missing_pct = (df.isnull().sum().sum() / (len(df) * len(df.columns))) * 100
        quality_score -= missing_pct * 2
        
        if missing_pct > 20:
            validation_result['warnings'].append(f"High missing data rate: {missing_pct:.1f}%")
        
        # Duplicate names
        if name_col and df[name_col].duplicated().any():
            duplicates = df[name_col].duplicated().sum()
            validation_result['warnings'].append(f"Found {duplicates} duplicate company names")
            quality_score -= duplicates * 5
        
        # Market share validation
        if 'market_share' in df.columns:
            market_share_sum = df['market_share'].sum()
            if market_share_sum > 110:  # Allow some tolerance
                validation_result['warnings'].append(f"Market shares sum to {market_share_sum:.1f}% (>100%)")
            elif market_share_sum < 80:
                validation_result['warnings'].append(f"Market shares sum to {market_share_sum:.1f}% (<80%)")
        
        # Outlier detection
        for col in numeric_cols:
            Q1 = df[col].quantile(0.25)
            Q3 = df[col].quantile(0.75)
            IQR = Q3 - Q1
            
            outliers = df[(df[col] < Q1 - 1.5 * IQR) | (df[col] > Q3 + 1.5 * IQR)]
            if len(outliers) > 0:
                validation_result['warnings'].append(f"Found {len(outliers)} outliers in {col}")
        
        validation_result['data_quality_score'] = max(0, min(100, quality_score))
        
        # Recommendations
        if validation_result['data_quality_score'] < 70:
            validation_result['recommendations'].append("Consider data cleaning before analysis")
        
        if missing_pct > 10:
            validation_result['recommendations'].append("Fill missing values or exclude incomplete records")
        
        return validation_result
    
    def suggest_data_corrections(self, df: pd.DataFrame) -> pd.DataFrame:
        """Suggest and apply basic data corrections"""
        corrected_df = df.copy()
        
        # Standardize column names
        corrected_df.columns = corrected_df.columns.str.lower().str.replace(' ', '_')
        
        # Handle market share normalization
        if 'market_share' in corrected_df.columns:
            # Convert percentages > 1 to decimal
            high_values = corrected_df['market_share'] > 1
            if high_values.any():
                corrected_df.loc[high_values, 'market_share'] = corrected_df.loc[high_values, 'market_share'] / 100
        
        # Fill missing numeric values with median
        numeric_cols = corrected_df.select_dtypes(include=[np.number]).columns
        for col in numeric_cols:
            if corrected_df[col].isnull().any():
                median_val = corrected_df[col].median()
                corrected_df[col].fillna(median_val, inplace=True)
        
        # Remove duplicate rows based on name column
        name_variations = ['name', 'company', 'competitor', 'brand']
        for col in name_variations:
            if col in corrected_df.columns:
                corrected_df = corrected_df.drop_duplicates(subset=[col], keep='first')
                break
        
        return corrected_df


def validate_text_inputs(problem: str, objective: str) -> Dict[str, Any]:
    """Validate text inputs for problem and objective"""
    validation = {
        'is_valid': True,
        'errors': [],
        'warnings': [],
        'suggestions': []
    }
    
    # Problem validation
    if not problem or len(problem.strip()) < 10:
        validation['errors'].append("Problem description too short (minimum 10 characters)")
        validation['is_valid'] = False
    elif len(problem) > 1000:
        validation['warnings'].append("Problem description very long - consider summarizing")
    
    # Objective validation
    if not objective or len(objective.strip()) < 5:
        validation['errors'].append("Objective too short (minimum 5 characters)")
        validation['is_valid'] = False
    elif len(objective) > 200:
        validation['warnings'].append("Objective very long - consider making it more concise")
    
    # Content quality checks
    if problem:
        # Check for question words
        question_words = ['what', 'how', 'why', 'when', 'where', 'should', 'can', 'will']
        if not any(word in problem.lower() for word in question_words):
            validation['suggestions'].append("Consider framing the problem as a question")
        
        # Check for business context
        business_terms = ['revenue', 'profit', 'market', 'customer', 'growth', 'cost', 'strategy']
        if not any(term in problem.lower() for term in business_terms):
            validation['suggestions'].append("Include business context in problem description")
    
    return validation


def check_data_consistency(analysis_data: Dict[str, Any]) -> Dict[str, Any]:
    """Check consistency across different data inputs"""
    consistency_check = {
        'is_consistent': True,
        'issues': [],
        'warnings': []
    }
    
    # Check financial data consistency
    profit_data = analysis_data.get('profit', {})
    tam_data = analysis_data.get('tam', {})
    
    if profit_data and tam_data:
        current_revenue = profit_data.get('revenue', 0)
        tam_monthly = tam_data.get('tam_monthly_inr', 0)
        
        if current_revenue > tam_monthly:
            consistency_check['issues'].append(
                "Current revenue exceeds calculated TAM - check market sizing assumptions"
            )
            consistency_check['is_consistent'] = False
        
        # Check if revenue is reasonable percentage of TAM
        if tam_monthly > 0:
            market_penetration = (current_revenue / tam_monthly) * 100
            if market_penetration > 50:
                consistency_check['warnings'].append(
                    f"High market penetration ({market_penetration:.1f}%) - validate TAM calculation"
                )
    
    return consistency_check


def generate_data_quality_report(df: pd.DataFrame) -> Dict[str, Any]:
    """Generate comprehensive data quality report"""
    if df.empty:
        return {'error': 'No data provided'}
    
    report = {
        'overview': {
            'total_rows': len(df),
            'total_columns': len(df.columns),
            'memory_usage_mb': df.memory_usage(deep=True).sum() / 1024 / 1024
        },
        'completeness': {},
        'validity': {},
        'uniqueness': {},
        'consistency': {}
    }
    
    # Completeness analysis
    missing_data = df.isnull().sum()
    report['completeness'] = {
        'missing_values_by_column': missing_data.to_dict(),
        'overall_completeness_pct': ((len(df) * len(df.columns) - missing_data.sum()) / 
                                   (len(df) * len(df.columns))) * 100
    }
    
    # Validity analysis
    numeric_cols = df.select_dtypes(include=[np.number]).columns
    for col in numeric_cols:
        if col in df.columns:
            negative_count = (df[col] < 0).sum()
            zero_count = (df[col] == 0).sum()
            
            report['validity'][col] = {
                'negative_values': negative_count,
                'zero_values': zero_count,
                'infinite_values': np.isinf(df[col]).sum()
            }
    
    # Uniqueness analysis
    for col in df.columns:
        unique_count = df[col].nunique()
        report['uniqueness'][col] = {
            'unique_values': unique_count,
            'uniqueness_pct': (unique_count / len(df)) * 100,
            'duplicates': len(df) - unique_count
        }
    
    return report
