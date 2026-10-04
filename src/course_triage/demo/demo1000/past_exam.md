# DEMO1000 Final exam (previous year)

**Question 1.** `df` has the index labels `10, 20, 30, 40`.
How many rows do `df.loc[10:30]` and `df.iloc[0:2]` return?

**Question 2.** The column `price` holds `4.0, NaN, 6.0`.
What is `df["price"].mean()`?

**Question 3.** After running the code below, does `df` still contain rows with missing values? Why?

```python
df.dropna()
print(df.isna().sum().sum())
```

**Question 4.** Write one line that gives the total `sales` for each `cafe`.
